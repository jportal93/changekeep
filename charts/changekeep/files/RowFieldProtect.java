package io.changekeep.transforms;

import java.util.HashMap;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

import org.apache.kafka.common.config.ConfigDef;
import org.apache.kafka.connect.connector.ConnectRecord;
import org.apache.kafka.connect.data.Field;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.errors.DataException;
import org.apache.kafka.connect.transforms.Transformation;

/**
 * Encrypts columns of PostgreSQL, MySQL and SQL Server change events before they leave the connector.
 *
 * A column is written as `schema.table.column` (`database.table.column` in MySQL). Only plain text columns can
 * be encrypted: for any other type, or for a column of the primary key, the connector stops instead of
 * delivering the value.
 */
public class RowFieldProtect<R extends ConnectRecord<R>> implements Transformation<R> {

    private Protector protector;
    private final Map<String, Optional<Map<String, Protector.Action>>> byTable = new ConcurrentHashMap<>();

    @Override
    public void configure(Map<String, ?> settings) {
        close();
        byTable.clear();
        protector = Protector.from(settings);
    }

    /** For tests. */
    public void use(Protector replacement) {
        byTable.clear();
        protector = replacement;
    }

    private Optional<Map<String, Protector.Action>> rulesFor(String table) {
        return byTable.computeIfAbsent(table, name -> {
            Map<String, Protector.Action> columns = new HashMap<>();
            String prefix = name + ".";
            for (Map.Entry<String, Protector.Action> rule : protector.rules().entrySet()) {
                if (rule.getKey().startsWith(prefix) && rule.getKey().indexOf('.', prefix.length()) < 0) {
                    columns.put(rule.getKey().substring(prefix.length()), rule.getValue());
                }
            }
            return columns.isEmpty() ? Optional.empty() : Optional.of(columns);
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
        if (sourceField == null || sourceField.schema().type() != Schema.Type.STRUCT || value.getStruct("source") == null) {
            return record;
        }
        Struct source = value.getStruct("source");
        Schema sourceSchema = source.schema();
        if (sourceSchema.field("table") == null || (sourceSchema.field("schema") == null && sourceSchema.field("db") == null)) {
            return record;
        }
        String table = source.getString(sourceSchema.field("schema") != null ? "schema" : "db") + "." + source.getString("table");
        Optional<Map<String, Protector.Action>> found = rulesFor(table);
        if (found.isEmpty()) {
            return record;
        }
        try {
            Struct copy = new Struct(schema);
            for (Field field : schema.fields()) {
                Object content = value.get(field);
                if (content instanceof Struct && (field.name().equals("before") || field.name().equals("after"))) {
                    content = protectRow((Struct) content, found.get(), table, record.keySchema());
                }
                copy.put(field, content);
            }
            return record.newRecord(record.topic(), record.kafkaPartition(), record.keySchema(), record.key(), schema, copy, record.timestamp());
        }
        catch (Protector.ProtectionException e) {
            throw e;
        }
        catch (RuntimeException e) {
            throw new DataException("Changekeep could not protect the personal data of an event of " + table
                    + " and stopped instead of delivering it unprotected (" + e.getClass().getSimpleName() + ")");
        }
    }

    private Struct protectRow(Struct row, Map<String, Protector.Action> columns, String table, Schema keySchema) {
        String subjectColumn = protector.subjectField(table);
        Object subjectValue = subjectColumn == null || row.schema().field(subjectColumn) == null ? null : row.get(subjectColumn);
        String subject = subjectValue == null ? null : String.valueOf(subjectValue);
        Struct copy = new Struct(row.schema());
        for (Field field : row.schema().fields()) {
            Object content = row.get(field);
            Protector.Action action = columns.get(field.name());
            if (action != null && content != null) {
                if (field.schema().type() != Schema.Type.STRING || field.schema().name() != null) {
                    throw new Protector.ProtectionException("Changekeep stopped: column " + table + "." + field.name()
                            + " is not plain text and cannot be encrypted. Use drop for it");
                }
                if (keySchema != null && keySchema.type() == Schema.Type.STRUCT && keySchema.field(field.name()) != null) {
                    throw new Protector.ProtectionException("Changekeep stopped: column " + table + "." + field.name()
                            + " is part of the primary key and cannot be encrypted");
                }
                content = protector.apply(action, (String) content, subject);
            }
            copy.put(field, content);
        }
        return copy;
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
