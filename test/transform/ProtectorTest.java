import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Function;

import org.apache.kafka.common.config.ConfigException;
import org.apache.kafka.connect.data.Schema;
import org.apache.kafka.connect.data.SchemaBuilder;
import org.apache.kafka.connect.data.Struct;
import org.apache.kafka.connect.source.SourceRecord;
import org.bson.BsonDocument;

import io.changekeep.transforms.MongoFieldProtect;
import io.changekeep.transforms.Protector;
import io.changekeep.transforms.RowFieldProtect;

/** Encryption, keys per person and the transform for SQL sources. Run by test/transform/run.sh. */
public class ProtectorTest {

    static final byte[] MASTER = Base64.getDecoder().decode(System.getenv("CK_PII_KEY"));
    static final byte[] NEXT = Base64.getDecoder().decode("bmV4dC1rZXktMDEyMzQ1Njc4OWFiY2RlZmdoaWprbG0=");
    static final String STARS = "**********";
    static int checks;

    static final class Store implements Protector.Backend {
        final Map<String, String[]> rows = new HashMap<>();
        int reads;
        boolean down;

        public String[] find(String subject) {
            if (down) {
                throw new Protector.ProtectionException("the key store could not be read");
            }
            reads++;
            return rows.get(subject);
        }

        public void insert(String subject, String keyId, String wrappedKey) {
            rows.putIfAbsent(subject, new String[] { keyId, wrappedKey });
        }

        public void close() {
        }
    }

    static void check(String what, boolean ok) {
        checks++;
        if (!ok) {
            throw new AssertionError(what);
        }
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

    static Map<String, String> settings(String... pairs) {
        Map<String, String> out = new HashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            out.put(pairs[i], pairs[i + 1]);
        }
        return out;
    }

    static String openSource(String value) {
        return openSource(value, MASTER);
    }

    static String openSource(String value, byte[] key) {
        String[] parts = value.split("\\.");
        check("written as ck1.<key id>.<data>", parts.length == 3 && parts[0].equals("ck1") && parts[1].equals(Protector.keyId(key)));
        return new String(Protector.open(key, parts[2]), StandardCharsets.UTF_8);
    }

    /** What a reader does: find the key by its id, open it with the key of the source, open the value. */
    static String openPerson(String value, Store store) {
        String[] parts = value.split("\\.");
        check("written as ck2.<key id>.<data>", parts.length == 3 && parts[0].equals("ck2") && parts[1].matches("[0-9a-f]{32}"));
        for (String[] row : store.rows.values()) {
            if (row[0].equals(parts[1])) {
                if (row[1] == null) {
                    return null;
                }
                String[] wrapped = row[1].split("\\.");
                byte[] wrapping = wrapped[0].equals(Protector.keyId(MASTER)) ? MASTER : NEXT;
                return new String(Protector.open(Protector.open(wrapping, wrapped[1]), parts[2]), StandardCharsets.UTF_8);
            }
        }
        return null;
    }

    static final Schema KEY = SchemaBuilder.struct().field("id", Schema.INT32_SCHEMA).build();
    static final Schema ROW = SchemaBuilder.struct().optional()
            .field("id", Schema.INT32_SCHEMA).field("customer", Schema.OPTIONAL_INT64_SCHEMA).field("address", Schema.OPTIONAL_STRING_SCHEMA)
            .field("diagnosis", Schema.OPTIONAL_STRING_SCHEMA).field("status", Schema.OPTIONAL_STRING_SCHEMA).field("amount", Schema.OPTIONAL_INT32_SCHEMA)
            .field("seen", SchemaBuilder.string().optional().name("io.debezium.time.ZonedTimestamp").build()).build();

    static SourceRecord rowEvent(Schema source, Struct sourceValue, Struct before, Struct after) {
        Schema value = SchemaBuilder.struct().field("before", ROW).field("after", ROW).field("source", source).field("op", Schema.STRING_SCHEMA).build();
        Struct content = new Struct(value).put("before", before).put("after", after).put("source", sourceValue).put("op", "u");
        return new SourceRecord(Map.of("p", "1"), Map.of("o", "2"), "topic", null, KEY, new Struct(KEY).put("id", 1), value, content);
    }

    static Struct row(Long customer, String address, String diagnosis) {
        return new Struct(ROW).put("id", 1).put("customer", customer).put("address", address).put("diagnosis", diagnosis).put("status", "open").put("amount", 5);
    }

    static Struct image(SourceRecord record, String name) {
        return ((Struct) record.value()).getStruct(name);
    }

    public static void main(String[] args) {
        String sealed = Protector.seal(MASTER, "hola".getBytes(StandardCharsets.UTF_8));
        check("a value opens with its key", new String(Protector.open(MASTER, sealed), StandardCharsets.UTF_8).equals("hola"));
        check("the same value never encrypts to the same text", !sealed.equals(Protector.seal(MASTER, "hola".getBytes(StandardCharsets.UTF_8))));
        byte[] other = MASTER.clone();
        other[0] ^= 1;
        check("another key does not open it", fails(() -> Protector.open(other, sealed), Protector.ProtectionException.class, null));
        String tampered = sealed.substring(0, sealed.length() - 2) + (sealed.endsWith("AA") ? "BB" : "AA");
        check("a changed value does not open", fails(() -> Protector.open(MASTER, tampered), Protector.ProtectionException.class, null));
        check("an empty value opens", Protector.open(MASTER, Protector.seal(MASTER, new byte[0])).length == 0);

        Store store = new Store();
        Protector p = Protector.from(settings("encrypt.fields", "public.orders.address", "shred.fields", "public.orders.diagnosis,shop.orders.profile.diagnosis",
                "shred.subjects", "public.orders=customer,shop.orders=profile.customer", "shred.scope", "crm", "store.cache.seconds", "0"), System::getenv, store);
        check("encrypt", openSource(p.apply(Protector.Action.ENCRYPT, "Av. Uno 123", null)).equals("Av. Uno 123"));

        String first = p.apply(Protector.Action.SHRED, "asthma", "7");
        String second = p.apply(Protector.Action.SHRED, "diabetes", "7");
        String third = p.apply(Protector.Action.SHRED, "asthma", "8");
        check("a person's value opens through the store", "asthma".equals(openPerson(first, store)) && "diabetes".equals(openPerson(second, store)));
        check("one key per person", first.split("\\.")[1].equals(second.split("\\.")[1]) && !first.split("\\.")[1].equals(third.split("\\.")[1]));
        check("two people, two rows in the store", store.rows.size() == 2);
        check("the store does not hold the person in clear", store.rows.keySet().stream().allMatch(k -> k.matches("[0-9a-f]{64}")));
        check("the key of the source does not open a person's value", fails(() -> Protector.open(MASTER, first.split("\\.")[2]), Protector.ProtectionException.class, null));
        check("without a person the value is masked", p.apply(Protector.Action.SHRED, "asthma", null).equals(STARS));

        String subjectSeven = store.rows.entrySet().stream().filter(e -> e.getValue()[0].equals(first.split("\\.")[1])).findFirst().get().getKey();
        store.rows.get(subjectSeven)[1] = null;
        check("after shredding, the old values cannot be opened", openPerson(first, store) == null && openPerson(second, store) == null);
        check("after shredding, the other person still opens", "asthma".equals(openPerson(third, store)));
        check("after shredding, new values of that person are masked", p.apply(Protector.Action.SHRED, "new", "7").equals(STARS));
        check("after shredding, no new key is made for that person", store.rows.size() == 2 && store.rows.get(subjectSeven)[1] == null);

        Store cached = new Store();
        Protector slow = Protector.from(settings("shred.fields", "a.b.c", "shred.subjects", "a.b=d", "shred.scope", "x"), System::getenv, cached);
        slow.apply(Protector.Action.SHRED, "v", "1");
        int reads = cached.reads;
        slow.apply(Protector.Action.SHRED, "v", "1");
        check("a key is remembered for a while", cached.reads == reads);
        cached.down = true;
        check("a new person with the store down stops the connector", fails(() -> slow.apply(Protector.Action.SHRED, "v", "2"), Protector.ProtectionException.class, null));

        Protector otherKey = Protector.from(settings("shred.fields", "a.b.c", "shred.subjects", "a.b=d", "shred.scope", "crm", "store.cache.seconds", "0"),
                name -> name.equals("CK_PII_KEY") ? Base64.getEncoder().encodeToString(other) : null, store);
        check("a store written with another key stops the connector", fails(() -> otherKey.apply(Protector.Action.SHRED, "v", "8"), Protector.ProtectionException.class, null));

        check("a key that is not 32 bytes is refused", fails(() -> Protector.from(settings("encrypt.fields", "a.b.c"), n -> "c2hvcnQ=", null), ConfigException.class, null));
        check("a missing key is refused", fails(() -> Protector.from(settings("encrypt.fields", "a.b.c"), n -> null, null), ConfigException.class, null));
        check("shred without a store address is refused", fails(() -> Protector.from(settings("shred.fields", "a.b.c", "shred.scope", "x"),
                n -> n.equals("CK_PII_KEY") ? System.getenv("CK_PII_KEY") : null, null), ConfigException.class, null));

        RowFieldProtect<SourceRecord> rows = new RowFieldProtect<>();
        rows.use(p);
        Schema pg = SchemaBuilder.struct().field("db", Schema.STRING_SCHEMA).field("schema", Schema.STRING_SCHEMA).field("table", Schema.STRING_SCHEMA).build();
        Struct pgOrders = new Struct(pg).put("db", "shop").put("schema", "public").put("table", "orders");
        SourceRecord in = rowEvent(pg, pgOrders, row(8L, "Calle Vieja 1", "flu"), row(8L, "Calle Nueva 2", "asthma"));
        SourceRecord out = rows.apply(in);
        check("row, after encrypted", openSource(image(out, "after").getString("address")).equals("Calle Nueva 2"));
        check("row, before encrypted", openSource(image(out, "before").getString("address")).equals("Calle Vieja 1"));
        check("row, person's value", "asthma".equals(openPerson(image(out, "after").getString("diagnosis"), store)));
        check("row, other columns kept", image(out, "after").getString("status").equals("open") && image(out, "after").getInt32("amount") == 5
                && image(out, "after").getInt64("customer") == 8L);
        check("row, key and offset kept", out.key().equals(in.key()) && out.sourceOffset().equals(in.sourceOffset()));
        check("row, nothing in clear", !out.value().toString().contains("Calle") && !out.value().toString().contains("asthma") && !out.value().toString().contains("flu"));
        SourceRecord shredded = rows.apply(rowEvent(pg, pgOrders, null, row(7L, "x", "asthma")));
        check("row of a shredded person is masked", image(shredded, "after").getString("diagnosis").equals(STARS) && image(shredded, "before") == null);
        SourceRecord nobody = rows.apply(rowEvent(pg, pgOrders, null, row(null, null, "asthma")));
        check("row without a person is masked, and an empty column stays empty", image(nobody, "after").getString("diagnosis").equals(STARS) && image(nobody, "after").get("address") == null);
        SourceRecord elsewhere = rowEvent(pg, new Struct(pg).put("db", "shop").put("schema", "public").put("table", "invoices"), null, row(8L, "x", "y"));
        check("another table is not touched", rows.apply(elsewhere) == elsewhere);

        Schema my = SchemaBuilder.struct().field("db", Schema.STRING_SCHEMA).field("table", Schema.STRING_SCHEMA).build();
        RowFieldProtect<SourceRecord> mysql = new RowFieldProtect<>();
        mysql.use(Protector.from(settings("encrypt.fields", "shop.orders.address"), System::getenv, null));
        SourceRecord mine = mysql.apply(rowEvent(my, new Struct(my).put("db", "shop").put("table", "orders"), null, row(1L, "Calle 3", "kept")));
        check("a table named by its database", openSource(image(mine, "after").getString("address")).equals("Calle 3") && image(mine, "after").getString("diagnosis").equals("kept"));

        RowFieldProtect<SourceRecord> wrong = new RowFieldProtect<>();
        wrong.use(Protector.from(settings("encrypt.fields", "public.orders.amount"), System::getenv, null));
        check("a number column stops the connector", fails(() -> wrong.apply(in), Protector.ProtectionException.class, "5"));
        wrong.use(Protector.from(settings("encrypt.fields", "public.orders.seen"), System::getenv, null));
        Struct timed = row(8L, "a", "b").put("seen", "2026-01-01T00:00:00Z");
        check("a timestamp column stops the connector", fails(() -> wrong.apply(rowEvent(pg, pgOrders, null, timed)), Protector.ProtectionException.class, "2026"));
        Schema textKey = SchemaBuilder.struct().field("address", Schema.STRING_SCHEMA).build();
        Schema value = in.valueSchema();
        SourceRecord keyed = new SourceRecord(Map.of(), Map.of(), "topic", null, textKey, new Struct(textKey).put("address", "Calle Nueva 2"), value, in.value());
        check("a primary key column stops the connector", fails(() -> rows.apply(keyed), Protector.ProtectionException.class, "Calle"));

        MongoFieldProtect<SourceRecord> mongo = new MongoFieldProtect<>();
        mongo.use(Protector.from(settings("encrypt.fields", "shop.orders.address,shop.orders.visits.note", "shred.fields", "shop.orders.profile.diagnosis",
                "tokenize.fields", "shop.orders.profile.customer", "shred.subjects", "shop.orders=profile.customer", "shred.scope", "crm", "store.cache.seconds", "0"),
                System::getenv, store));
        String document = "{\"_id\": 1,\"address\": \"Calle 9\",\"visits\": [{\"note\": \"first\"},{\"note\": \"second\"}],"
                + "\"profile\": {\"customer\": {\"$numberLong\": \"8\"},\"diagnosis\": \"asthma\"},\"n\": 3}";
        SourceRecord doc = mongo.apply(MongoFieldProtectTest.event("shop", "orders", null, document,
                "{\"profile.diagnosis\": \"flu\",\"address\": \"Calle 10\",\"n\": 4}"));
        BsonDocument after = MongoFieldProtectTest.after(doc);
        check("document, encrypted", openSource(after.getString("address").getValue()).equals("Calle 9"));
        check("document, array encrypted one by one", openSource(after.getArray("visits").get(1).asDocument().getString("note").getValue()).equals("second"));
        check("document, person read from a nested field that is itself tokenized",
                "asthma".equals(openPerson(after.getDocument("profile").getString("diagnosis").getValue(), store))
                        && after.getDocument("profile").getString("customer").getValue().matches("[0-9a-f]{64}"));
        BsonDocument updated = MongoFieldProtectTest.updated(doc);
        check("document update, person taken from the full document", "flu".equals(openPerson(updated.getString("profile.diagnosis").getValue(), store)));
        check("document update, encrypted and other field kept", openSource(updated.getString("address").getValue()).equals("Calle 10") && updated.getInt32("n").getValue() == 4);
        SourceRecord gone = mongo.apply(MongoFieldProtectTest.event("shop", "orders", null,
                "{\"_id\": 2,\"profile\": {\"customer\": 7,\"diagnosis\": \"asthma\"}}", null));
        check("document of a shredded person is masked", MongoFieldProtectTest.after(gone).getDocument("profile").getString("diagnosis").getValue().equals(STARS));

        String next = Base64.getEncoder().encodeToString(NEXT);
        Function<String, String> rotated = name -> name.equals("CK_PII_KEY") ? next : name.equals("CK_PII_KEYS_OLD") ? " " + System.getenv("CK_PII_KEY") + " , " : null;
        Protector turned = Protector.from(settings("encrypt.fields", "public.orders.address", "shred.fields", "public.orders.diagnosis",
                "shred.subjects", "public.orders=customer", "shred.scope", "crm", "store.cache.seconds", "0"), rotated, store);
        check("the id of a key is short and does not change", Protector.keyId(MASTER).matches("[0-9a-f]{8}") && Protector.keyId(MASTER).equals(Protector.keyId(MASTER.clone()))
                && !Protector.keyId(MASTER).equals(Protector.keyId(NEXT)));
        check("after a rotation, new values carry the new key", openSource(turned.apply(Protector.Action.ENCRYPT, "Calle 5", null), NEXT).equals("Calle 5"));
        String sameKey = turned.apply(Protector.Action.SHRED, "later", "8");
        check("after a rotation, a person keeps their key", sameKey.split("\\.")[1].equals(third.split("\\.")[1]) && "later".equals(openPerson(sameKey, store)));
        String newcomer = turned.apply(Protector.Action.SHRED, "hello", "44");
        String wrappedNew = store.rows.values().stream().filter(r -> r[0].equals(newcomer.split("\\.")[1])).findFirst().get()[1];
        check("after a rotation, new people are wrapped with the new key", wrappedNew.startsWith(Protector.keyId(NEXT) + ".") && "hello".equals(openPerson(newcomer, store)));
        check("after a rotation, a shredded person stays shredded", turned.apply(Protector.Action.SHRED, "x", "7").equals(STARS));
        Protector forgot = Protector.from(settings("shred.fields", "a.b.c", "shred.subjects", "a.b=d", "shred.scope", "crm", "store.cache.seconds", "0"),
                name -> name.equals("CK_PII_KEY") ? next : null, store);
        check("without the earlier key the connector stops and says which one is missing",
                fails(() -> forgot.apply(Protector.Action.SHRED, "v", "8"), Protector.ProtectionException.class, null)
                        && !fails(() -> forgot.apply(Protector.Action.SHRED, "v", "44"), RuntimeException.class, null));

        System.out.println(checks + " checks passed");
    }
}
