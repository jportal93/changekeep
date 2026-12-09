import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.SchemaBuilder;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.source.SourceRecord;
import org.bson.BsonDocument;

import io.changekeep.transforms.MongoFieldProtect;

/** Run by test/transform/run.sh inside the Debezium Server image, with CK_PII_SALT set. */
public class MongoFieldProtectTest {

    static final String SALT = System.getenv("CK_PII_SALT");
    static final Schema SOURCE = SchemaBuilder.struct().field("db", Schema.STRING_SCHEMA).field("collection", Schema.STRING_SCHEMA).build();
    static final Schema UPDATE = SchemaBuilder.struct().optional()
            .field("removedFields", SchemaBuilder.array(Schema.STRING_SCHEMA).optional().build())
            .field("updatedFields", Schema.OPTIONAL_STRING_SCHEMA).build();
    static final Schema VALUE = SchemaBuilder.struct()
            .field("before", Schema.OPTIONAL_STRING_SCHEMA).field("after", Schema.OPTIONAL_STRING_SCHEMA)
            .field("updateDescription", UPDATE).field("source", SOURCE).field("op", Schema.STRING_SCHEMA).build();
    static int checks;

    static MongoFieldProtect<SourceRecord> transform(String mask, String tokenize) {
        MongoFieldProtect<SourceRecord> t = new MongoFieldProtect<>();
        Map<String, String> settings = new HashMap<>();
        settings.put("mask.fields", mask);
        settings.put("tokenize.fields", tokenize);
        t.configure(settings);
        return t;
    }

    static SourceRecord event(String db, String collection, String before, String after, String updated) {
        Struct value = new Struct(VALUE).put("before", before).put("after", after).put("op", "c")
                .put("source", new Struct(SOURCE).put("db", db).put("collection", collection));
        if (updated != null) {
            value.put("updateDescription", new Struct(UPDATE).put("removedFields", List.of("old")).put("updatedFields", updated));
        }
        return new SourceRecord(Map.of("p", "1"), Map.of("o", "2"), "topic", null, Schema.STRING_SCHEMA, "{\"id\":1}", VALUE, value);
    }

    static BsonDocument after(SourceRecord record) {
        return BsonDocument.parse(((Struct) record.value()).getString("after"));
    }

    static BsonDocument updated(SourceRecord record) {
        return BsonDocument.parse(((Struct) record.value()).getStruct("updateDescription").getString("updatedFields"));
    }

    static String token(String text) throws Exception {
        byte[] hash = MessageDigest.getInstance("SHA-256").digest((SALT + text).getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte b : hash) {
            hex.append(String.format("%02x", b));
        }
        return hex.toString();
    }

    static void check(String what, boolean ok) {
        checks++;
        if (!ok) {
            throw new AssertionError(what);
        }
    }

    static void same(String what, Object expected, Object actual) {
        check(what + ": expected " + expected + " but was " + actual, expected.equals(actual));
    }

    static boolean fails(Runnable action, Class<?> type, String forbidden) {
        try {
            action.run();
            return false;
        }
        catch (RuntimeException e) {
            return type.isInstance(e) && (forbidden == null || !String.valueOf(e.getMessage()).contains(forbidden));
        }
    }

    public static void main(String[] args) throws Exception {
        String stars = "**********";
        MongoFieldProtect<SourceRecord> t = transform("shop.orders.contact.phone,shop.orders.name,shop.orders.contacts.value,shop.orders.tags",
                "shop.orders.email,shop.orders.profile.ids.number,shop.orders.code");

        String document = "{\"_id\": {\"$oid\": \"64b7f0f0f0f0f0f0f0f0f0f0\"},\"n\": {\"$numberLong\": \"7\"},\"when\": {\"$date\": 1700000000000},"
                + "\"email\": \"ana@example.com\",\"name\": \"Ana Rojas\",\"contact\": {\"phone\": \"+56 9 1234 5678\",\"city\": \"Santiago\"},"
                + "\"contacts\": [{\"kind\": \"mobile\",\"value\": \"+56 9 1111 2222\"},{\"kind\": \"home\",\"value\": \"+56 2 3333 4444\"}],"
                + "\"tags\": [\"vip\",\"late payer\"],\"profile\": {\"ids\": [{\"number\": \"12.345.678-5\"}]},\"code\": 12345,\"empty\": null}";
        SourceRecord in = event("shop", "orders", null, document, null);
        SourceRecord out = t.apply(in);
        BsonDocument doc = after(out);
        same("email tokenized", token("ana@example.com"), doc.getString("email").getValue());
        same("name masked", stars, doc.getString("name").getValue());
        same("nested masked", stars, doc.getDocument("contact").getString("phone").getValue());
        same("nested sibling kept", "Santiago", doc.getDocument("contact").getString("city").getValue());
        same("array of documents, first", stars, doc.getArray("contacts").get(0).asDocument().getString("value").getValue());
        same("array of documents, second", stars, doc.getArray("contacts").get(1).asDocument().getString("value").getValue());
        same("array of documents, sibling kept", "home", doc.getArray("contacts").get(1).asDocument().getString("kind").getValue());
        same("array of strings, size kept", 2, doc.getArray("tags").size());
        same("array of strings, first", stars, doc.getArray("tags").get(0).asString().getValue());
        same("array of strings, second", stars, doc.getArray("tags").get(1).asString().getValue());
        same("array inside a document inside the path", token("12.345.678-5"),
                doc.getDocument("profile").getArray("ids").get(0).asDocument().getString("number").getValue());
        same("a number is tokenized over its text", token("12345"), doc.getString("code").getValue());
        check("types of other fields kept", doc.get("_id").isObjectId() && doc.get("n").isInt64() && doc.get("when").isDateTime() && doc.get("empty").isNull());
        String text = ((Struct) out.value()).getString("after");
        for (String raw : new String[] {"ana@example.com", "Ana Rojas", "1234 5678", "1111 2222", "3333 4444", "vip", "late payer", "12.345.678-5", "12345"}) {
            check("value still present: " + raw, !text.contains(raw));
        }
        check("key, topic and offset kept", out.key().equals(in.key()) && out.topic().equals(in.topic())
                && out.sourceOffset().equals(in.sourceOffset()) && out.sourcePartition().equals(in.sourcePartition()));
        same("op kept", "c", ((Struct) out.value()).getString("op"));

        String harmless = "{\"_id\": {\"$oid\": \"64b7f0f0f0f0f0f0f0f0f0f0\"},  \"n\":1, \"contact\": {\"city\": \"Lima\"}, \"email\": null}";
        same("a document without protected values is delivered byte for byte", harmless,
                ((Struct) t.apply(event("shop", "orders", null, harmless, null)).value()).getString("after"));

        SourceRecord other = event("shop", "customers", null, document, null);
        check("another collection is not touched", t.apply(other) == other);
        SourceRecord dotted = event("shop", "orders.archive", null, document, null);
        check("a collection whose name extends another is not touched", t.apply(dotted) == dotted);

        MongoFieldProtect<SourceRecord> dots = transform("shop.orders.archive.name", "");
        same("collection name with a dot", stars, after(dots.apply(dotted)).getString("name").getValue());
        same("and the shorter collection reads it as a path", "Ana Rojas", after(dots.apply(in)).getString("name").getValue());

        SourceRecord update = t.apply(event("shop", "orders", document, document,
                "{\"email\": \"new@example.com\",\"contact.phone\": \"+56 9 0000 0000\",\"contacts.1.value\": \"+56 9 7777 7777\","
                        + "\"contact\": {\"phone\": \"+56 9 8888 8888\",\"city\": \"Lima\"},\"contacts\": [{\"value\": \"+56 9 6666 6666\"}],"
                        + "\"profile.ids.0\": {\"number\": \"9.999.999-9\"},\"name.first\": \"Ana\",\"status\": \"paid\",\"contacts.1.kind\": \"work\"}"));
        BsonDocument fields = updated(update);
        same("update, top level", token("new@example.com"), fields.getString("email").getValue());
        same("update, dotted path", stars, fields.getString("contact.phone").getValue());
        same("update, position in an array", stars, fields.getString("contacts.1.value").getValue());
        same("update, parent document", stars, fields.getDocument("contact").getString("phone").getValue());
        same("update, parent document sibling", "Lima", fields.getDocument("contact").getString("city").getValue());
        same("update, whole array", stars, fields.getArray("contacts").get(0).asDocument().getString("value").getValue());
        same("update, element of an array", token("9.999.999-9"), fields.getDocument("profile.ids.0").getString("number").getValue());
        same("update, below a protected field", stars, fields.getString("name.first").getValue());
        same("update, other field kept", "paid", fields.getString("status").getValue());
        same("update, sibling in an array kept", "work", fields.getString("contacts.1.kind").getValue());
        same("update, removed fields kept", List.of("old"), ((Struct) update.value()).getStruct("updateDescription").getArray("removedFields"));
        same("before is protected too", stars, BsonDocument.parse(((Struct) update.value()).getString("before")).getString("name").getValue());

        SourceRecord delete = t.apply(event("shop", "orders", null, null, null));
        check("delete without documents", ((Struct) delete.value()).get("after") == null && ((Struct) delete.value()).get("before") == null);
        SourceRecord tombstone = new SourceRecord(Map.of(), Map.of(), "topic", null, Schema.STRING_SCHEMA, "k", null, null);
        check("tombstone passes", t.apply(tombstone) == tombstone);
        Schema beat = SchemaBuilder.struct().field("ts_ms", Schema.INT64_SCHEMA).build();
        SourceRecord heartbeat = new SourceRecord(Map.of(), Map.of(), "topic", null, null, null, beat, new Struct(beat).put("ts_ms", 1L));
        check("heartbeat passes", t.apply(heartbeat) == heartbeat);

        check("an unreadable document stops the connector, and the error does not quote it",
                fails(() -> t.apply(event("shop", "orders", null, "{\"email\": \"leak@example.com\", broken", null)),
                        org.apache.kafka.connect.errors.DataException.class, "leak@example.com"));
        check("_id cannot be protected", fails(() -> transform("shop.orders._id", "").apply(in), RuntimeException.class, null));
        check("a field needs database and collection", fails(() -> transform("orders.email", ""), org.apache.kafka.common.config.ConfigException.class, null));

        Map<String, String> missing = new HashMap<>();
        missing.put("tokenize.fields", "shop.orders.email");
        missing.put("salt.env", "CK_NOT_SET");
        check("tokenize without a salt is refused", fails(() -> new MongoFieldProtect<SourceRecord>().configure(missing),
                org.apache.kafka.common.config.ConfigException.class, null));
        Map<String, String> onlyMask = new HashMap<>();
        onlyMask.put("mask.fields", "shop.orders.name");
        onlyMask.put("mask.length", "4");
        onlyMask.put("salt.env", "CK_NOT_SET");
        MongoFieldProtect<SourceRecord> four = new MongoFieldProtect<>();
        four.configure(onlyMask);
        same("mask length, and mask alone needs no salt", "****", after(four.apply(in)).getString("name").getValue());

        System.out.println(checks + " checks passed");
    }
}
