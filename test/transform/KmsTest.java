import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import org.apache.kafka.common.config.ConfigException;

import com.sun.net.httpserver.HttpServer;

import io.changekeep.transforms.Kms;

/** The requests sent to each key service, against a local stand-in. Real services are covered by test/transform/kms.sh. */
public class KmsTest {

    static int checks;

    static void check(String what, boolean ok) {
        checks++;
        if (!ok) {
            throw new AssertionError(what);
        }
    }

    static String failure(Runnable action) {
        try {
            action.run();
            return null;
        }
        catch (ConfigException e) {
            return String.valueOf(e.getMessage());
        }
    }

    static Map<String, String> settings(String... pairs) {
        Map<String, String> out = new HashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            out.put(pairs[i], pairs[i + 1]);
        }
        return out;
    }

    public static void main(String[] args) throws Exception {
        byte[] key = new byte[32];
        for (int i = 0; i < 32; i++) {
            key[i] = (byte) (i * 7);
        }
        String plain = Base64.getEncoder().encodeToString(key);
        List<String> seen = new ArrayList<>();
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            String body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
            String path = exchange.getRequestURI().getPath();
            String query = exchange.getRequestURI().getQuery();
            seen.add(exchange.getRequestMethod() + " " + path + (query == null ? "" : "?" + query) + " | " + exchange.getRequestHeaders().getFirst("Authorization") + " | "
                    + exchange.getRequestHeaders().getFirst("X-Vault-Token") + " | " + body);
            String answer;
            int status = 200;
            if (body.contains("refuse-me")) {
                status = 403;
                answer = "{\"error\": {\"status\": \"PERMISSION_DENIED\", \"message\": \"secret detail\"}}";
            }
            else if (path.endsWith("/oauth2/v2.0/token")) {
                status = body.contains("bad-secret") ? 401 : 200;
                answer = status == 200 ? "{\"access_token\": \"azure-token\"}" : "{\"error\": \"invalid_client\", \"error_description\": \"secret detail\"}";
            }
            else if (path.endsWith("/decrypt") && path.startsWith("/keys/")) {
                answer = "{\"kid\": \"k\", \"value\": \"" + Base64.getUrlEncoder().withoutPadding().encodeToString(Base64.getDecoder().decode(plain)) + "\"}";
            }
            else if (path.endsWith(":decrypt")) {
                answer = "{\"plaintext\": \"" + (body.contains("short") ? "c2hvcnQ=" : plain) + "\"}";
            }
            else if (path.endsWith("/login")) {
                answer = "{\"auth\": {\"client_token\": \"token-from-login\"}}";
            }
            else {
                answer = "{\"data\": {\"plaintext\": \"" + plain + "\"}}";
            }
            byte[] out = answer.getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(status, out.length);
            exchange.getResponseBody().write(out);
            exchange.close();
        });
        server.start();
        String address = "http://127.0.0.1:" + server.getAddress().getPort();
        try {
            check("without a service the key is plain base64", java.util.Arrays.equals(new Kms(settings(), n -> null).open("CK_PII_KEY", plain), key));
            check("a short key is refused", failure(() -> new Kms(settings(), n -> null).open("CK_PII_KEY", "c2hvcnQ=")) != null);
            check("an unknown service is refused", failure(() -> new Kms(settings("kms.provider", "other"), n -> null)) != null);

            String name = "projects/p/locations/global/keyRings/r/cryptoKeys/k";
            Kms google = new Kms(settings("kms.provider", "gcp", "kms.gcp.key", name, "kms.gcp.endpoint", address), n -> null).withGoogleToken(() -> "google-token");
            check("google, key opened", java.util.Arrays.equals(google.open("CK_PII_KEY", "d3JhcHBlZA=="), key));
            check("google, request", seen.get(seen.size() - 1).equals("POST /v1/" + name + ":decrypt | Bearer google-token | null | {\"ciphertext\":\"d3JhcHBlZA==\"}"));
            String refused = failure(() -> google.open("CK_PII_KEY", "refuse-me"));
            check("google, a refusal names the status and nothing else", refused != null && refused.contains("403") && refused.contains("PERMISSION_DENIED")
                    && !refused.contains("secret detail") && !refused.contains("refuse-me") && !refused.contains("google-token"));
            check("google, a wrapped value that is not a 32 byte key is refused", failure(() -> google.open("CK_PII_KEY", "short")) != null);
            check("google, the key name is checked", failure(() -> new Kms(settings("kms.provider", "gcp", "kms.gcp.key", "k"), n -> null)
                    .withGoogleToken(() -> "t").open("CK_PII_KEY", "x")) != null);

            Kms vault = new Kms(settings("kms.provider", "vault", "kms.vault.address", address + "/", "kms.vault.key", "changekeep", "kms.vault.auth", "token"),
                    n -> n.equals("CK_VAULT_TOKEN") ? "vault-token" : null);
            check("vault with a token, key opened", java.util.Arrays.equals(vault.open("CK_PII_KEY", "vault:v1:abc"), key));
            check("vault with a token, request", seen.get(seen.size() - 1).equals("POST /v1/transit/decrypt/changekeep | null | vault-token | {\"ciphertext\":\"vault:v1:abc\"}"));

            java.nio.file.Path jwt = java.nio.file.Files.createTempFile("jwt", "");
            java.nio.file.Files.writeString(jwt, "service-account-jwt\n");
            Kms kubernetes = new Kms(settings("kms.provider", "vault", "kms.vault.address", address, "kms.vault.key", "k2", "kms.vault.mount", "keys",
                    "kms.vault.role", "changekeep", "kms.vault.tokenFile", jwt.toString()), n -> null);
            check("vault with the service account, key opened", java.util.Arrays.equals(kubernetes.open("CK_PII_KEY", "vault:v1:abc"), key));
            String login = seen.get(seen.size() - 2);
            check("vault with the service account, login", login.startsWith("POST /v1/auth/kubernetes/login | null | null | ")
                    && login.contains("\"role\":\"changekeep\"") && login.contains("\"jwt\":\"service-account-jwt\""));
            check("vault with the service account, request", seen.get(seen.size() - 1).startsWith("POST /v1/keys/decrypt/k2 | null | token-from-login | "));
            check("vault, the role is required", failure(() -> new Kms(settings("kms.provider", "vault", "kms.vault.address", address, "kms.vault.key", "k",
                    "kms.vault.tokenFile", jwt.toString()), n -> null).open("CK_PII_KEY", "x")) != null);

            java.nio.file.Path notPem = java.nio.file.Files.createTempFile("ca", ".pem");
            java.nio.file.Files.writeString(notPem, "not a certificate");
            String badCa = failure(() -> new Kms(settings("kms.provider", "vault", "kms.vault.address", "https://vault.invalid", "kms.vault.key", "k", "kms.vault.auth", "token",
                    "kms.vault.caFile", notPem.toString()), n -> "t").open("CK_PII_KEY", "x"));
            check("vault, a certificate authority file that is not PEM is refused before any request", badCa != null && badCa.contains("PEM"));
            String noCa = failure(() -> new Kms(settings("kms.provider", "vault", "kms.vault.address", "https://vault.invalid", "kms.vault.key", "k", "kms.vault.auth", "token",
                    "kms.vault.caFile", "/does/not/exist"), n -> "t").open("CK_PII_KEY", "x"));
            check("vault, a missing certificate authority file is refused", noCa != null && noCa.contains("/does/not/exist"));
            int sentBefore = seen.size();
            String notHttps = failure(() -> new Kms(settings("kms.provider", "vault", "kms.vault.address", address, "kms.vault.key", "k", "kms.vault.auth", "token",
                    "kms.vault.caFile", notPem.toString()), n -> "t").open("CK_PII_KEY", "x"));
            check("vault, a certificate authority with an address that is not https is refused before any request", notHttps != null && notHttps.contains("https://") && seen.size() == sentBefore);

            Map<String, String> azureSettings = settings("kms.provider", "azure", "kms.azure.vaultUrl", address + "/", "kms.azure.key", "pii");
            Map<String, String> identity = new HashMap<>(Map.of("AZURE_TENANT_ID", "tenant-1", "AZURE_CLIENT_ID", "client-1",
                    "AZURE_FEDERATED_TOKEN_FILE", jwt.toString(), "AZURE_AUTHORITY_HOST", address + "/"));
            Kms azure = new Kms(azureSettings, identity::get);
            check("azure, key opened with the version that wrapped it", java.util.Arrays.equals(azure.open("CK_PII_KEY", address + "/keys/pii/abc123  ab+/cd=="), key));
            String signIn = seen.get(seen.size() - 2);
            check("azure, sign-in with the identity of the pod", signIn.startsWith("POST /tenant-1/oauth2/v2.0/token | null | null | ")
                    && signIn.contains("grant_type=client_credentials") && signIn.contains("client_id=client-1") && signIn.contains("client_assertion=service-account-jwt")
                    && signIn.contains("client_assertion_type=urn%3Aietf%3Aparams%3Aoauth%3Aclient-assertion-type%3Ajwt-bearer")
                    && signIn.contains("scope=https%3A%2F%2F0.0.1%2F.default") && !signIn.contains("client_secret"));
            check("azure, request", seen.get(seen.size() - 1).equals("POST /keys/pii/abc123/decrypt?api-version=7.4 | Bearer azure-token | null | "
                    + "{\"alg\":\"RSA-OAEP-256\",\"value\":\"ab-_cd\"}") || seen.get(seen.size() - 1).equals(
                            "POST /keys/pii/abc123/decrypt?api-version=7.4 | Bearer azure-token | null | {\"value\":\"ab-_cd\",\"alg\":\"RSA-OAEP-256\"}"));
            int before = seen.size();
            check("azure, without the version of the key nothing is sent", String.valueOf(failure(() -> azure.open("CK_PII_KEY", "abcd"))).contains("kms.azure.version")
                    && seen.size() == before);
            Kms pinned = new Kms(settings("kms.provider", "azure", "kms.azure.vaultUrl", address, "kms.azure.key", "pii", "kms.azure.version", "v9",
                    "kms.azure.scope", "https://vault.azure.net/.default"), identity::get);
            pinned.open("CK_PII_KEY", "abcd");
            check("azure, a version and a scope can be set", seen.get(seen.size() - 1).startsWith("POST /keys/pii/v9/decrypt?api-version=7.4 | ")
                    && seen.get(seen.size() - 2).contains("scope=https%3A%2F%2Fvault.azure.net%2F.default"));
            String elsewhere = failure(() -> azure.open("CK_PII_KEY", "https://evil.example/keys/pii/abc123 abcd"));
            int requests = seen.size();
            check("azure, a wrapped key that names another vault or key is refused before any request",
                    elsewhere != null && failure(() -> azure.open("CK_PII_KEY", address + "/keys/other/abc123 abcd")) != null
                            && failure(() -> azure.open("CK_PII_KEY", address + "/keys/pii/abc/../x abcd")) != null && seen.size() == requests);
            identity.remove("AZURE_FEDERATED_TOKEN_FILE");
            check("azure, without credentials the connector says what is missing", String.valueOf(failure(() -> pinned.open("CK_PII_KEY", "abcd"))).contains("AZURE_FEDERATED_TOKEN_FILE"));
            identity.put("AZURE_CLIENT_SECRET", "good secret");
            check("azure, sign-in with a client secret", java.util.Arrays.equals(pinned.open("CK_PII_KEY", "abcd"), key)
                    && seen.get(seen.size() - 2).contains("client_secret=good+secret") && !seen.get(seen.size() - 2).contains("client_assertion"));
            identity.put("AZURE_CLIENT_SECRET", "bad-secret");
            String denied = failure(() -> pinned.open("CK_PII_KEY", "abcd"));
            check("azure, a refused sign-in names the status and nothing else", denied != null && denied.contains("401") && denied.contains("invalid_client")
                    && !denied.contains("secret detail") && !denied.contains("bad-secret"));
        }
        finally {
            server.stop(0);
        }
        System.out.println(checks + " checks passed");
    }
}
