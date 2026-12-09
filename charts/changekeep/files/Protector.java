package io.changekeep.transforms;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Function;

import javax.crypto.Cipher;
import javax.crypto.Mac;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

import org.apache.kafka.common.config.ConfigDef;
import org.apache.kafka.common.config.ConfigException;
import org.apache.kafka.connect.errors.DataException;

/**
 * What the Changekeep transforms share: the declared rules, and how a value is masked, tokenized or encrypted.
 *
 * Encrypted values are written as `ck1.<key id>.<data>` (the key of the source) or `ck2.<key id>.<data>` (the
 * key of a person). The id of a source key is the first 8 hexadecimal characters of SHA-256("changekeep-key-id" + key),
 * so that values written before a rotation can still be matched to their key. `<data>` is URL-safe base64 of 24 random bytes followed by the AES-256-GCM ciphertext and tag. The
 * key of each value is HMAC-SHA256(key, "changekeep-v1" + first 12 random bytes); the other 12 are the nonce.
 * Deriving a key per value removes the limit on how many values one key may encrypt.
 */
public final class Protector implements AutoCloseable {

    public enum Action { MASK, TOKENIZE, ENCRYPT, SHRED }

    /** An error whose message is safe to log: it never carries a value. */
    public static final class ProtectionException extends DataException {
        private static final long serialVersionUID = 1L;

        public ProtectionException(String message) {
            super(message);
        }
    }

    /** Where the keys of each person are kept. */
    public interface Backend extends AutoCloseable {
        /** Returns {key id, wrapped key}, with a null wrapped key once the person was shredded, or null if unknown. */
        String[] find(String subject);

        void insert(String subject, String keyId, String wrappedKey);

        @Override
        void close();
    }

    public static final ConfigDef CONFIG = new ConfigDef()
            .define("mask.fields", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "Fields replaced by asterisks")
            .define("mask.length", ConfigDef.Type.INT, 10, ConfigDef.Importance.LOW, "Number of asterisks")
            .define("tokenize.fields", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "Fields replaced by SHA-256 of salt and value")
            .define("salt.env", ConfigDef.Type.STRING, "CK_PII_SALT", ConfigDef.Importance.HIGH, "Environment variable with the salt")
            .define("encrypt.fields", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "Fields encrypted with the key of the source")
            .define("shred.fields", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "Fields encrypted with the key of each person")
            .define("shred.subjects", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "table=field that identifies the person")
            .define("shred.scope", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "Name shared by the tables whose people are the same")
            .define("key.env", ConfigDef.Type.STRING, "CK_PII_KEY", ConfigDef.Importance.HIGH, "Environment variable with the key")
            .define("keys.old.env", ConfigDef.Type.STRING, "CK_PII_KEYS_OLD", ConfigDef.Importance.LOW, "Environment variable with earlier keys, separated by commas")
            .define("kms.provider", ConfigDef.Type.STRING, "", ConfigDef.Importance.HIGH, "aws, azure, gcp or vault when the keys are wrapped by a key management service")
            .define("kms.azure.vaultUrl", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.azure.key", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.azure.version", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.azure.algorithm", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.azure.scope", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.aws.region", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.aws.endpoint", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.aws.stsEndpoint", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.gcp.key", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.gcp.endpoint", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.address", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.mount", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.key", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.auth", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.authMount", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.role", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.tokenFile", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("kms.vault.caFile", ConfigDef.Type.STRING, "", ConfigDef.Importance.LOW, "")
            .define("store.url.env", ConfigDef.Type.STRING, "CK_KEYSTORE_URL", ConfigDef.Importance.HIGH, "Environment variable with the JDBC address of the key store")
            .define("store.user.env", ConfigDef.Type.STRING, "CK_KEYSTORE_USER", ConfigDef.Importance.HIGH, "Environment variable with its user")
            .define("store.password.env", ConfigDef.Type.STRING, "CK_KEYSTORE_PASSWORD", ConfigDef.Importance.HIGH, "Environment variable with its password")
            .define("store.table", ConfigDef.Type.STRING, "changekeep_keys", ConfigDef.Importance.LOW, "Table of the key store")
            .define("store.cache.seconds", ConfigDef.Type.INT, 60, ConfigDef.Importance.LOW, "How long a key is remembered before the store is asked again");

    private static final SecureRandom RANDOM = new SecureRandom();
    private static final byte[] LABEL = "changekeep-v1".getBytes(StandardCharsets.UTF_8);

    private final Map<String, Action> rules = new LinkedHashMap<>();
    private final Map<String, String> subjects = new HashMap<>();
    private String mask;
    private byte[] salt = new byte[0];
    private byte[] key;
    private String keyId;
    private final Map<String, byte[]> ring = new HashMap<>();
    private String scope = "";
    private KeyStore store;

    private Protector() {
    }

    public static Protector from(Map<String, ?> settings) {
        return from(settings, System::getenv, null);
    }

    /** `environment` and `backend` can be replaced in tests. */
    public static Protector from(Map<String, ?> settings, Function<String, String> environment, Backend backend) {
        Protector p = new Protector();
        p.addRules(text(settings, "mask.fields", ""), Action.MASK);
        p.addRules(text(settings, "tokenize.fields", ""), Action.TOKENIZE);
        p.addRules(text(settings, "encrypt.fields", ""), Action.ENCRYPT);
        p.addRules(text(settings, "shred.fields", ""), Action.SHRED);
        int length = number(settings, "mask.length", 10);
        if (length < 1 || length > 256) {
            throw new ConfigException("mask.length must be between 1 and 256");
        }
        p.mask = "*".repeat(length);
        if (p.rules.containsValue(Action.TOKENIZE)) {
            String name = text(settings, "salt.env", "CK_PII_SALT");
            String value = environment.apply(name);
            if (value == null || !value.matches("[A-Za-z0-9_-]{32,}")) {
                throw new ConfigException(name + " must be at least 32 characters of letters, digits, - or _");
            }
            p.salt = value.getBytes(StandardCharsets.UTF_8);
        }
        boolean shred = p.rules.containsValue(Action.SHRED);
        if (shred || p.rules.containsValue(Action.ENCRYPT)) {
            Kms kms = new Kms(settings, environment);
            String name = text(settings, "key.env", "CK_PII_KEY");
            p.key = kms.open(name, environment.apply(name));
            p.keyId = keyId(p.key);
            p.ring.put(p.keyId, p.key);
            String oldName = text(settings, "keys.old.env", "CK_PII_KEYS_OLD");
            String old = environment.apply(oldName);
            for (String item : (old == null ? "" : old).split(",")) {
                if (!item.trim().isEmpty()) {
                    byte[] earlier = kms.open(oldName, item);
                    p.ring.put(keyId(earlier), earlier);
                }
            }
        }
        if (shred) {
            for (String pair : text(settings, "shred.subjects", "").split(",")) {
                int at = pair.lastIndexOf('=');
                if (at > 0 && at < pair.trim().length() - 1) {
                    p.subjects.put(pair.substring(0, at).trim(), pair.substring(at + 1).trim());
                }
            }
            p.scope = text(settings, "shred.scope", "");
            if (p.scope.isEmpty()) {
                throw new ConfigException("shred.scope is required");
            }
            if (backend == null) {
                String urlName = text(settings, "store.url.env", "CK_KEYSTORE_URL");
                String url = environment.apply(urlName);
                if (url == null || !url.startsWith("jdbc:")) {
                    throw new ConfigException(urlName + " must be the JDBC address of the key store, for example jdbc:postgresql://host:5432/database");
                }
                String table = text(settings, "store.table", "changekeep_keys");
                if (!table.matches("[A-Za-z0-9_.]+")) {
                    throw new ConfigException("store.table can only have letters, digits, _ and .");
                }
                backend = new JdbcBackend(url, environment.apply(text(settings, "store.user.env", "CK_KEYSTORE_USER")),
                        environment.apply(text(settings, "store.password.env", "CK_KEYSTORE_PASSWORD")), table);
            }
            p.store = new KeyStore(backend, p.keyId, p.ring, number(settings, "store.cache.seconds", 60));
        }
        return p;
    }

    private static String text(Map<String, ?> settings, String name, String fallback) {
        Object value = settings.get(name);
        return value == null ? fallback : value.toString().trim();
    }

    private static int number(Map<String, ?> settings, String name, int fallback) {
        try {
            return Integer.parseInt(text(settings, name, Integer.toString(fallback)));
        }
        catch (NumberFormatException e) {
            throw new ConfigException(name + " must be a number");
        }
    }

    private void addRules(String list, Action action) {
        for (String item : list.split(",")) {
            String rule = item.trim();
            if (rule.isEmpty()) {
                continue;
            }
            if (rule.split("\\.").length < 3 || rule.startsWith(".") || rule.endsWith(".") || rule.contains("..")) {
                throw new ConfigException("field " + rule + " must be written as database.collection.field or schema.table.column");
            }
            rules.put(rule, action);
        }
    }

    /** Every declared field, as `table.field`, with its action. */
    public Map<String, Action> rules() {
        return rules;
    }

    /** The field that identifies the person in a table, or null. */
    public String subjectField(String table) {
        return subjects.get(table);
    }

    /** The protected form of a value. `subject` identifies the person and is only used by SHRED. */
    public String apply(Action action, String value, String subject) {
        switch (action) {
            case MASK:
                return mask;
            case TOKENIZE:
                return token(value);
            case ENCRYPT:
                return "ck1." + keyId + "." + seal(key, value.getBytes(StandardCharsets.UTF_8));
            default:
                if (subject == null || subject.isEmpty()) {
                    return mask;
                }
                KeyStore.Entry entry = store.keyFor(hex(sha256(new byte[0], scope + ":" + subject)));
                return entry.key == null ? mask : "ck2." + entry.keyId + "." + seal(entry.key, value.getBytes(StandardCharsets.UTF_8));
        }
    }

    private String token(String value) {
        return hex(sha256(salt, value));
    }

    /** The public name of a source key. It says which key wrote a value without revealing the key. */
    public static String keyId(byte[] key) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            digest.update("changekeep-key-id".getBytes(StandardCharsets.UTF_8));
            return hex(digest.digest(key)).substring(0, 8);
        }
        catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    private static byte[] sha256(byte[] prefix, String value) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            digest.update(prefix);
            return digest.digest(value.getBytes(StandardCharsets.UTF_8));
        }
        catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    static String hex(byte[] bytes) {
        StringBuilder out = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            out.append(Character.forDigit((b >> 4) & 0xF, 16)).append(Character.forDigit(b & 0xF, 16));
        }
        return out.toString();
    }

    private static Cipher cipher(int mode, byte[] key, byte[] random) throws GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        mac.update(LABEL);
        mac.update(random, 0, 12);
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(mode, new SecretKeySpec(mac.doFinal(), "AES"), new GCMParameterSpec(128, random, 12, 12));
        return cipher;
    }

    public static String seal(byte[] key, byte[] plain) {
        try {
            byte[] random = new byte[24];
            RANDOM.nextBytes(random);
            byte[] sealed = cipher(Cipher.ENCRYPT_MODE, key, random).doFinal(plain);
            byte[] out = Arrays.copyOf(random, 24 + sealed.length);
            System.arraycopy(sealed, 0, out, 24, sealed.length);
            return Base64.getUrlEncoder().withoutPadding().encodeToString(out);
        }
        catch (GeneralSecurityException e) {
            throw new ProtectionException("a value could not be encrypted (" + e.getClass().getSimpleName() + ")");
        }
    }

    public static byte[] open(byte[] key, String data) {
        try {
            byte[] in = Base64.getUrlDecoder().decode(data);
            return cipher(Cipher.DECRYPT_MODE, key, in).doFinal(in, 24, in.length - 24);
        }
        catch (GeneralSecurityException | RuntimeException e) {
            throw new ProtectionException("a value could not be opened with this key");
        }
    }

    @Override
    public void close() {
        if (store != null) {
            store.backend.close();
        }
    }

    /** Remembers keys for a short time, so that shredding a person reaches a running connector. */
    static final class KeyStore {

        static final class Entry {
            final String keyId;
            final byte[] key;
            final long loaded;

            Entry(String keyId, byte[] key, long loaded) {
                this.keyId = keyId;
                this.key = key;
                this.loaded = loaded;
            }
        }

        final Backend backend;
        private final String currentId;
        private final Map<String, byte[]> ring;
        private final long keepNanos;
        private final LinkedHashMap<String, Entry> cache = new LinkedHashMap<>(256, 0.75f, true) {
            private static final long serialVersionUID = 1L;

            @Override
            protected boolean removeEldestEntry(Map.Entry<String, Entry> eldest) {
                return size() > 50000;
            }
        };

        KeyStore(Backend backend, String currentId, Map<String, byte[]> ring, int keepSeconds) {
            this.backend = backend;
            this.currentId = currentId;
            this.ring = ring;
            this.keepNanos = keepSeconds * 1_000_000_000L;
        }

        synchronized Entry keyFor(String subject) {
            Entry entry = cache.get(subject);
            if (entry != null && System.nanoTime() - entry.loaded < keepNanos) {
                return entry;
            }
            String[] row = backend.find(subject);
            if (row == null) {
                byte[] fresh = new byte[32];
                byte[] id = new byte[16];
                RANDOM.nextBytes(fresh);
                RANDOM.nextBytes(id);
                backend.insert(subject, hex(id), currentId + "." + seal(ring.get(currentId), fresh));
                row = backend.find(subject);
                if (row == null) {
                    throw new ProtectionException("the key store did not keep a new key");
                }
            }
            byte[] key = null;
            if (row[1] != null) {
                int dot = row[1].indexOf('.');
                byte[] wrapping = dot < 0 ? null : ring.get(row[1].substring(0, dot));
                if (wrapping == null) {
                    throw new ProtectionException("a key in the store was wrapped with a source key this connector does not have"
                            + (dot < 0 ? "" : " (" + row[1].substring(0, dot) + ")") + ": add it to CK_PII_KEYS_OLD");
                }
                try {
                    key = open(wrapping, row[1].substring(dot + 1));
                }
                catch (ProtectionException e) {
                    throw new ProtectionException("a key in the store cannot be opened with the key of this source");
                }
            }
            entry = new Entry(row[0], key, System.nanoTime());
            cache.put(subject, entry);
            return entry;
        }
    }

    /** A table in any database whose JDBC driver is in the image. */
    static final class JdbcBackend implements Backend {
        private final String url;
        private final String user;
        private final String password;
        private final String table;
        private Connection connection;

        JdbcBackend(String url, String user, String password, String table) {
            this.url = url;
            this.user = user;
            this.password = password;
            this.table = table;
        }

        private Connection connection() throws SQLException {
            if (connection == null || connection.isClosed()) {
                DriverManager.setLoginTimeout(15);
                connection = DriverManager.getConnection(url, user, password);
                connection.setAutoCommit(true);
            }
            return connection;
        }

        private String[] read(String subject) throws SQLException {
            try (PreparedStatement statement = connection().prepareStatement("SELECT key_id, wrapped_key FROM " + table + " WHERE subject = ?")) {
                statement.setQueryTimeout(15);
                statement.setString(1, subject);
                try (ResultSet rows = statement.executeQuery()) {
                    return rows.next() ? new String[] { rows.getString(1).trim(), rows.getString(2) } : null;
                }
            }
        }

        @Override
        public synchronized String[] find(String subject) {
            try {
                return read(subject);
            }
            catch (SQLException first) {
                close();
                try {
                    return read(subject);
                }
                catch (SQLException second) {
                    close();
                    throw new ProtectionException("the key store could not be read (SQL state " + second.getSQLState() + ")");
                }
            }
        }

        @Override
        public synchronized void insert(String subject, String keyId, String wrappedKey) {
            try (PreparedStatement statement = connection().prepareStatement(
                    "INSERT INTO " + table + " (subject, key_id, wrapped_key, created_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)")) {
                statement.setQueryTimeout(15);
                statement.setString(1, subject);
                statement.setString(2, keyId);
                statement.setString(3, wrappedKey);
                statement.executeUpdate();
            }
            catch (SQLException e) {
                // Another writer may have created the key first. The read that follows decides.
            }
        }

        @Override
        public synchronized void close() {
            try {
                if (connection != null) {
                    connection.close();
                }
            }
            catch (SQLException e) {
                // Nothing to do with a connection that cannot be closed.
            }
            connection = null;
        }
    }
}
