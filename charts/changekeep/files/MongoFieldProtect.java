package io.changekeep.transforms;

import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

import org.apache.kafka.common.config.ConfigDef;
import org.apache.kafka.common.config.ConfigException;
import org.apache.kafka.connect.connector.ConnectRecord;
import org.apache.kafka.connect.data.Field;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.errors.DataException;
import org.apache.kafka.connect.transforms.Transformation;
import org.bson.BsonArray;
import org.bson.BsonDocument;
import org.bson.BsonString;
import org.bson.BsonValue;
import org.bson.json.JsonMode;
import org.bson.json.JsonWriterSettings;

/**
 * Masks, tokenizes or encrypts fields of MongoDB change events before they leave the connector.
 *
 * It rewrites the documents in `before`, `after` and `updateDescription.updatedFields`. A field is written as
 * `database.collection.path.to.field`; a path that crosses an array applies to every element.
 *
 * If a document cannot be read, the transform fails and the connector stops: an event is never delivered
 * with the fields it was told to protect.
 */
public class MongoFieldProtect<R extends ConnectRecord<R>> implements Transformation<R> {

    /** The same format the connector writes by default, so a rewritten document keeps its types. */
    @SuppressWarnings("deprecation")
    private static final JsonWriterSettings JSON = JsonWriterSettings.builder()
            .outputMode(JsonMode.STRICT).indent(true).indentCharacters("").newLineCharacters("").build();

    private static final class Node {
        Protector.Action action;
        final Map<String, Node> children = new HashMap<>();
    }

    /** What is known while one document is rewritten. */
    private static final class Pass {
        final String subject;
        boolean changed;

        Pass(String subject) {
            this.subject = subject;
        }
    }

    private Protector protector;
    private final Map<String, Optional<Node>> byNamespace = new ConcurrentHashMap<>();

    @Override
    public void configure(Map<String, ?> settings) {
        close();
        byNamespace.clear();
        protector = Protector.from(settings);
    }

    /** For tests. */
    public void use(Protector replacement) {
        byNamespace.clear();
        protector = replacement;
    }

    /** The rules of one collection as a tree of field names, or empty when it has none. */
    private Optional<Node> rulesFor(String namespace) {
        return byNamespace.computeIfAbsent(namespace, ns -> {
            Node root = new Node();
            String prefix = ns + ".";
            for (Map.Entry<String, Protector.Action> rule : protector.rules().entrySet()) {
                if (!rule.getKey().startsWith(prefix)) {
                    continue;
                }
                String path = rule.getKey().substring(prefix.length());
                if (path.equals("_id") || path.startsWith("_id.")) {
                    throw new ConfigException("_id of " + ns + " cannot be protected: it is the key of the event");
                }
                Node node = root;
                for (String part : path.split("\\.")) {
                    node = node.children.computeIfAbsent(part, p -> new Node());
                }
                node.action = rule.getValue();
            }
            return root.children.isEmpty() ? Optional.empty() : Optional.of(root);
        });
    }

    @Override
    public R apply(R record) {
        if (protector == null || protector.rules().isEmpty() || !(record.value() instanceof Struct)) {
            return record;
        }
        Struct value = (Struct) record.value();
        Schema schema = value.schema();
        Field sourceField = schema.field("source");
        if (sourceField == null || sourceField.schema().type() != Schema.Type.STRUCT) {
            return record;
        }
        Struct source = value.getStruct("source");
        if (source == null || source.schema().field("db") == null || source.schema().field("collection") == null) {
            return record;
        }
        String namespace = source.getString("db") + "." + source.getString("collection");
        Optional<Node> found = rulesFor(namespace);
        if (found.isEmpty()) {
            return record;
        }
        Node root = found.get();
        try {
            String subjectPath = protector.subjectField(namespace);
            BsonDocument before = document(value, "before");
            BsonDocument after = document(value, "after");
            String subjectBefore = subject(before, subjectPath);
            String subjectAfter = subject(after, subjectPath);
            Struct copy = new Struct(schema);
            for (Field field : schema.fields()) {
                Object content = value.get(field);
                if (field.name().equals("before") && before != null) {
                    content = protectDocument(before, (String) content, root, subjectBefore);
                }
                else if (field.name().equals("after") && after != null) {
                    content = protectDocument(after, (String) content, root, subjectAfter);
                }
                else if (content instanceof Struct && field.name().equals("updateDescription")) {
                    content = protectUpdate((Struct) content, root, subjectAfter != null ? subjectAfter : subjectBefore);
                }
                copy.put(field, content);
            }
            return record.newRecord(record.topic(), record.kafkaPartition(), record.keySchema(), record.key(), schema, copy, record.timestamp());
        }
        catch (Protector.ProtectionException e) {
            throw e;
        }
        catch (RuntimeException e) {
            throw new DataException("Changekeep could not protect the personal data of an event of " + namespace
                    + " and stopped instead of delivering it unprotected (" + e.getClass().getSimpleName() + ")");
        }
    }

    private static BsonDocument document(Struct value, String name) {
        Field field = value.schema().field(name);
        Object content = field == null ? null : value.get(field);
        return content instanceof String ? BsonDocument.parse((String) content) : null;
    }

    /** The value that identifies the person in a document, read before anything is rewritten. */
    private static String subject(BsonDocument document, String path) {
        if (document == null || path == null) {
            return null;
        }
        BsonValue current = document;
        for (String part : path.split("\\.")) {
            if (current == null || !current.isDocument()) {
                return null;
            }
            current = current.asDocument().get(part);
        }
        return current == null || current.isNull() || current.isDocument() || current.isArray() ? null : plain(current);
    }

    private String protectDocument(BsonDocument document, String json, Node root, String subject) {
        Pass pass = new Pass(subject);
        protectFields(document, root, pass);
        return pass.changed ? document.toJson(JSON) : json;
    }

    private Struct protectUpdate(Struct update, Node root, String subject) {
        Field field = update.schema().field("updatedFields");
        if (field == null || !(update.get(field) instanceof String)) {
            return update;
        }
        BsonDocument fields = BsonDocument.parse(update.getString("updatedFields"));
        Pass pass = new Pass(subject);
        for (Map.Entry<String, BsonValue> entry : fields.entrySet()) {
            entry.setValue(protectPath(entry.getKey().split("\\."), entry.getValue(), root, pass));
        }
        if (!pass.changed) {
            return update;
        }
        Struct copy = new Struct(update.schema());
        for (Field each : update.schema().fields()) {
            copy.put(each, each.name().equals("updatedFields") ? fields.toJson(JSON) : update.get(each));
        }
        return copy;
    }

    /** A key of updatedFields such as `contact.phone` or `contacts.0.value`: positions in arrays are skipped. */
    private BsonValue protectPath(String[] path, BsonValue value, Node root, Pass pass) {
        Node node = root;
        for (String part : path) {
            Node next = node.children.get(part);
            if (next == null) {
                if (!part.isEmpty() && part.chars().allMatch(Character::isDigit)) {
                    continue;
                }
                return value;
            }
            node = next;
            if (node.action != null) {
                return replace(value, node.action, pass);
            }
        }
        return protectValue(value, node, pass);
    }

    private void protectFields(BsonDocument document, Node node, Pass pass) {
        for (Map.Entry<String, Node> child : node.children.entrySet()) {
            BsonValue current = document.get(child.getKey());
            if (current != null) {
                document.put(child.getKey(), protectValue(current, child.getValue(), pass));
            }
        }
    }

    private BsonValue protectValue(BsonValue value, Node node, Pass pass) {
        if (node.action != null) {
            return replace(value, node.action, pass);
        }
        if (value.isDocument()) {
            protectFields(value.asDocument(), node, pass);
        }
        else if (value.isArray()) {
            BsonArray array = value.asArray();
            for (int i = 0; i < array.size(); i++) {
                array.set(i, protectValue(array.get(i), node, pass));
            }
        }
        return value;
    }

    private BsonValue replace(BsonValue value, Protector.Action action, Pass pass) {
        if (value.isNull()) {
            return value;
        }
        if (value.isArray()) {
            BsonArray out = new BsonArray();
            for (BsonValue item : value.asArray()) {
                out.add(replace(item, action, pass));
            }
            return out;
        }
        pass.changed = true;
        return new BsonString(protector.apply(action, plain(value), pass.subject));
    }

    private static String plain(BsonValue value) {
        switch (value.getBsonType()) {
            case STRING:
                return value.asString().getValue();
            case INT32:
                return Integer.toString(value.asInt32().getValue());
            case INT64:
                return Long.toString(value.asInt64().getValue());
            case DOUBLE:
                return Double.toString(value.asDouble().getValue());
            case DECIMAL128:
                return value.asDecimal128().getValue().toString();
            case BOOLEAN:
                return Boolean.toString(value.asBoolean().getValue());
            case OBJECT_ID:
                return value.asObjectId().getValue().toHexString();
            case DATE_TIME:
                return Long.toString(value.asDateTime().getValue());
            case DOCUMENT:
                return value.asDocument().toJson(JSON);
            default:
                return value.toString();
        }
    }

    @Override
    public ConfigDef config() {
        return Protector.CONFIG;
    }

    @Override
    public void close() {
        if (protector != null) {
            protector.close();
        }
    }
}
