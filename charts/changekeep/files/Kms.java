package io.changekeep.transforms;

import java.io.ByteArrayInputStream;
import java.io.InputStream;
import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.time.Duration;
import java.util.Base64;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.function.Supplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLException;
import javax.net.ssl.TrustManagerFactory;

import org.apache.kafka.common.config.ConfigException;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Opens the key of a source with a key management service, once, when the connector starts.
 *
 * The Secret then holds only the key wrapped by the service: it is useless without permission to call it.
 * Errors never carry the key, the wrapped key or a token.
 */
public final class Kms {

    private static final ObjectMapper JSON = new ObjectMapper();
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(15)).build();

    private final String provider;
    private final Map<String, ?> settings;
    private final Function<String, String> environment;
    private Supplier<String> googleToken = Kms::googleToken;

    public Kms(Map<String, ?> settings, Function<String, String> environment) {
        this.settings = settings;
        this.environment = environment;
        this.provider = text("kms.provider", "");
        if (!List.of("", "aws", "gcp", "vault", "azure").contains(provider)) {
            throw new ConfigException("kms.provider must be aws, azure, gcp or vault");
        }
    }

    /** For tests: where the Google access token comes from. */
    public Kms withGoogleToken(Supplier<String> supplier) {
        this.googleToken = supplier;
        return this;
    }

    private String text(String name, String fallback) {
        Object value = settings.get(name);
        return value == null || value.toString().trim().isEmpty() ? fallback : value.toString().trim();
    }

    private String required(String name) {
        String value = text(name, "");
        if (value.isEmpty()) {
            throw new ConfigException(name + " is required for kms.provider " + provider);
        }
        return value;
    }

    /** The 32 bytes of a key. `stored` is what the Secret holds: base64 of the key, or the key wrapped by the service. */
    public byte[] open(String name, String stored) {
        byte[] key;
        try {
            if (stored == null || stored.trim().isEmpty()) {
                key = new byte[0];
            }
            else if (provider.isEmpty()) {
                key = Base64.getDecoder().decode(stored.trim());
            }
            else if (provider.equals("aws")) {
                key = aws(stored.trim());
            }
            else if (provider.equals("gcp")) {
                key = gcp(stored.trim());
            }
            else if (provider.equals("azure")) {
                key = azure(stored.trim());
            }
            else {
                key = vault(stored.trim());
            }
        }
        catch (ConfigException e) {
            throw e;
        }
        catch (SSLException e) {
            throw new ConfigException(name + " could not be opened with " + provider + ": the certificate of the service is not trusted"
                    + (provider.equals("vault") ? text("kms.vault.caFile", "").isEmpty() ? ", set the certificate authority of Vault"
                            : ", it was not issued by the certificate authority given for Vault, or it does not name this address" : ""));
        }
        catch (IllegalArgumentException e) {
            key = new byte[0];
        }
        catch (Exception e) {
            throw new ConfigException(name + " could not be opened with " + provider + " (" + e.getClass().getSimpleName() + ")");
        }
        if (key.length != 32) {
            throw new ConfigException(provider.isEmpty()
                    ? name + " must be 32 random bytes in base64, for example the output of: openssl rand -base64 32"
                    : name + " must be a 32 byte key wrapped by " + provider);
        }
        return key;
    }

    private static JsonNode post(HttpRequest.Builder request, String body, String service) throws Exception {
        return post(HTTP, request, body, service);
    }

    private static JsonNode post(HttpClient client, HttpRequest.Builder request, String body, String service) throws Exception {
        HttpResponse<String> response = client.send(request.timeout(Duration.ofSeconds(20))
                .POST(HttpRequest.BodyPublishers.ofString(body)).build(), HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() / 100 != 2) {
            JsonNode error = null;
            try {
                error = JSON.readTree(response.body());
            }
            catch (Exception ignored) {
                // The status alone is reported.
            }
            String kind = error == null ? "" : error.path("__type").asText(error.path("error").isTextual() ? error.path("error").asText()
                    : error.path("error").path("status").asText(error.path("error").path("code").asText("")));
            throw new ConfigException(service + " refused the request: HTTP " + response.statusCode() + (kind.isEmpty() ? "" : " " + kind));
        }
        return JSON.readTree(response.body());
    }

    @SuppressWarnings("deprecation")
    private byte[] aws(String wrapped) throws Exception {
        String region = required("kms.aws.region");
        URI uri = URI.create(text("kms.aws.endpoint", "https://kms." + region + ".amazonaws.com") + "/");
        software.amazon.awssdk.auth.credentials.AwsCredentials credentials = awsCredentials(region);
        String body = JSON.writeValueAsString(Map.of("CiphertextBlob", wrapped));
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        software.amazon.awssdk.http.SdkHttpFullRequest unsigned = software.amazon.awssdk.http.SdkHttpFullRequest.builder()
                .method(software.amazon.awssdk.http.SdkHttpMethod.POST).uri(uri)
                .putHeader("Content-Type", "application/x-amz-json-1.1").putHeader("X-Amz-Target", "TrentService.Decrypt")
                .contentStreamProvider(() -> new ByteArrayInputStream(bytes)).build();
        software.amazon.awssdk.http.SdkHttpFullRequest signed = software.amazon.awssdk.auth.signer.Aws4Signer.create().sign(unsigned,
                software.amazon.awssdk.auth.signer.params.Aws4SignerParams.builder().awsCredentials(credentials).signingName("kms")
                        .signingRegion(software.amazon.awssdk.regions.Region.of(region)).build());
        HttpRequest.Builder request = HttpRequest.newBuilder(uri);
        signed.headers().forEach((header, values) -> {
            if (!header.equalsIgnoreCase("Host") && !header.equalsIgnoreCase("Content-Length")) {
                values.forEach(value -> request.header(header, value));
            }
        });
        return Base64.getDecoder().decode(post(request, body, "AWS KMS").path("Plaintext").asText());
    }

    /** The role of the service account when the cluster gives one, otherwise whatever the AWS SDK finds. */
    private software.amazon.awssdk.auth.credentials.AwsCredentials awsCredentials(String region) throws Exception {
        String role = environment.apply("AWS_ROLE_ARN");
        String tokenFile = environment.apply("AWS_WEB_IDENTITY_TOKEN_FILE");
        if (role == null || tokenFile == null) {
            return software.amazon.awssdk.auth.credentials.DefaultCredentialsProvider.builder().build().resolveCredentials();
        }
        String token = Files.readString(Path.of(tokenFile)).trim();
        String query = "Action=AssumeRoleWithWebIdentity&Version=2011-06-15&RoleSessionName=changekeep&RoleArn="
                + URLEncoder.encode(role, StandardCharsets.UTF_8) + "&WebIdentityToken=" + URLEncoder.encode(token, StandardCharsets.UTF_8);
        String endpoint = text("kms.aws.stsEndpoint", "https://sts." + region + ".amazonaws.com");
        HttpResponse<String> response = HTTP.send(HttpRequest.newBuilder(URI.create(endpoint + "/")).timeout(Duration.ofSeconds(20))
                .header("Content-Type", "application/x-www-form-urlencoded").POST(HttpRequest.BodyPublishers.ofString(query)).build(),
                HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() / 100 != 2) {
            throw new ConfigException("AWS did not give credentials for the role of the service account: HTTP " + response.statusCode());
        }
        return software.amazon.awssdk.auth.credentials.AwsSessionCredentials.create(tag(response.body(), "AccessKeyId"),
                tag(response.body(), "SecretAccessKey"), tag(response.body(), "SessionToken"));
    }

    private static String tag(String xml, String name) {
        Matcher matcher = Pattern.compile("<" + name + ">([^<]+)</" + name + ">").matcher(xml);
        if (!matcher.find()) {
            throw new ConfigException("AWS answered without " + name);
        }
        return matcher.group(1);
    }

    private byte[] gcp(String wrapped) throws Exception {
        String key = required("kms.gcp.key");
        if (!key.matches("projects/[^/]+/locations/[^/]+/keyRings/[^/]+/cryptoKeys/[^/]+")) {
            throw new ConfigException("kms.gcp.key must be written as projects/P/locations/L/keyRings/R/cryptoKeys/K");
        }
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(text("kms.gcp.endpoint", "https://cloudkms.googleapis.com") + "/v1/" + key + ":decrypt"))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + googleToken.get());
        return Base64.getDecoder().decode(post(request, JSON.writeValueAsString(Map.of("ciphertext", wrapped)), "Google Cloud KMS").path("plaintext").asText());
    }

    private static String googleToken() {
        try {
            com.google.auth.oauth2.GoogleCredentials credentials = com.google.auth.oauth2.GoogleCredentials.getApplicationDefault()
                    .createScoped(List.of("https://www.googleapis.com/auth/cloudkms"));
            credentials.refreshIfExpired();
            return credentials.getAccessToken().getTokenValue();
        }
        catch (java.io.IOException e) {
            throw new ConfigException("Google credentials were not found for this pod (" + e.getClass().getSimpleName() + ")");
        }
    }

    /**
     * Azure Key Vault keys are RSA and have versions: a wrapped key only opens with the version that wrapped it.
     * `wrapped` is the result of the encrypt operation, optionally preceded by the key id it returned and a space.
     */
    private byte[] azure(String wrapped) throws Exception {
        String key = required("kms.azure.vaultUrl").replaceAll("/+$", "") + "/keys/" + required("kms.azure.key");
        String[] parts = wrapped.split("\\s+");
        String target;
        if (parts.length == 2) {
            if (!parts[0].startsWith(key + "/") || !parts[0].substring(key.length() + 1).matches("[A-Za-z0-9]+")) {
                throw new ConfigException("the wrapped key names a key other than kms.azure.key in kms.azure.vaultUrl");
            }
            target = parts[0];
        }
        else if (parts.length == 1) {
            String version = text("kms.azure.version", "");
            if (!version.matches("[A-Za-z0-9]+")) {
                throw new ConfigException("azure needs the version of the key that wrapped this one: write it as <key id> <result>, or set kms.azure.version");
            }
            target = key + "/" + version;
        }
        else {
            throw new ConfigException("a key wrapped by azure is written as the result of encrypt, or as: <key id> <result>");
        }
        String data = parts[parts.length - 1].replace('+', '-').replace('/', '_').replaceAll("=+$", "");
        String scope = text("kms.azure.scope", "https://" + URI.create(key).getHost().replaceFirst("^[^.]+\\.", "") + "/.default");
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(target + "/decrypt?api-version=7.4"))
                .header("Content-Type", "application/json").header("Authorization", "Bearer " + azureToken(scope));
        String body = JSON.writeValueAsString(Map.of("alg", text("kms.azure.algorithm", "RSA-OAEP-256"), "value", data));
        return Base64.getUrlDecoder().decode(post(request, body, "Azure Key Vault").path("value").asText());
    }

    /** A token for the identity of the pod: workload identity when the cluster gives one, otherwise a client secret. */
    private String azureToken(String scope) throws Exception {
        String tenant = environment.apply("AZURE_TENANT_ID");
        String client = environment.apply("AZURE_CLIENT_ID");
        String tokenFile = environment.apply("AZURE_FEDERATED_TOKEN_FILE");
        String secret = environment.apply("AZURE_CLIENT_SECRET");
        if (tenant == null || client == null || (tokenFile == null && secret == null)) {
            throw new ConfigException("Azure credentials were not found for this pod: AZURE_TENANT_ID, AZURE_CLIENT_ID and either "
                    + "AZURE_FEDERATED_TOKEN_FILE (workload identity) or AZURE_CLIENT_SECRET");
        }
        String authority = environment.apply("AZURE_AUTHORITY_HOST");
        authority = (authority == null || authority.isEmpty() ? "https://login.microsoftonline.com" : authority).replaceAll("/+$", "");
        StringBuilder form = new StringBuilder("grant_type=client_credentials&client_id=").append(URLEncoder.encode(client, StandardCharsets.UTF_8))
                .append("&scope=").append(URLEncoder.encode(scope, StandardCharsets.UTF_8));
        if (tokenFile != null) {
            form.append("&client_assertion_type=").append(URLEncoder.encode("urn:ietf:params:oauth:client-assertion-type:jwt-bearer", StandardCharsets.UTF_8))
                    .append("&client_assertion=").append(URLEncoder.encode(Files.readString(Path.of(tokenFile)).trim(), StandardCharsets.UTF_8));
        }
        else {
            form.append("&client_secret=").append(URLEncoder.encode(secret, StandardCharsets.UTF_8));
        }
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(authority + "/" + tenant + "/oauth2/v2.0/token"))
                .header("Content-Type", "application/x-www-form-urlencoded");
        String token = post(request, form.toString(), "Azure sign-in").path("access_token").asText();
        if (token.isEmpty()) {
            throw new ConfigException("Azure sign-in answered without a token");
        }
        return token;
    }

    private byte[] vault(String wrapped) throws Exception {
        String address = required("kms.vault.address").replaceAll("/+$", "");
        HttpClient client = vaultClient(address);
        String token;
        if (text("kms.vault.auth", "kubernetes").equals("token")) {
            token = environment.apply("CK_VAULT_TOKEN");
            if (token == null || token.isEmpty()) {
                throw new ConfigException("CK_VAULT_TOKEN is required for kms.vault.auth token");
            }
        }
        else {
            String jwt = Files.readString(Path.of(text("kms.vault.tokenFile", "/var/run/secrets/kubernetes.io/serviceaccount/token"))).trim();
            JsonNode login = post(client, HttpRequest.newBuilder(URI.create(address + "/v1/auth/" + text("kms.vault.authMount", "kubernetes") + "/login"))
                    .header("Content-Type", "application/json"), JSON.writeValueAsString(Map.of("role", required("kms.vault.role"), "jwt", jwt)), "Vault login");
            token = login.path("auth").path("client_token").asText();
        }
        HttpRequest.Builder request = HttpRequest.newBuilder(URI.create(address + "/v1/" + text("kms.vault.mount", "transit") + "/decrypt/" + required("kms.vault.key")))
                .header("Content-Type", "application/json").header("X-Vault-Token", token);
        return Base64.getDecoder().decode(post(client, request, JSON.writeValueAsString(Map.of("ciphertext", wrapped)), "Vault").path("data").path("plaintext").asText());
    }

    /** With a certificate authority file, Vault is trusted only if that authority issued its certificate. */
    private HttpClient vaultClient(String address) throws Exception {
        String file = text("kms.vault.caFile", "");
        if (file.isEmpty()) {
            return HTTP;
        }
        if (!address.startsWith("https://")) {
            throw new ConfigException("kms.vault.address must start with https:// when a certificate authority is given for Vault");
        }
        KeyStore trusted = KeyStore.getInstance(KeyStore.getDefaultType());
        trusted.load(null, null);
        int count = 0;
        try (InputStream in = Files.newInputStream(Path.of(file))) {
            for (Certificate certificate : CertificateFactory.getInstance("X.509").generateCertificates(in)) {
                trusted.setCertificateEntry("vault-ca-" + count++, certificate);
            }
        }
        catch (Exception e) {
            throw new ConfigException("the certificate authority of Vault could not be read from " + file + " (" + e.getClass().getSimpleName() + "), it must hold certificates in PEM");
        }
        if (count == 0) {
            throw new ConfigException("the certificate authority of Vault in " + file + " holds no certificate, it must hold certificates in PEM");
        }
        TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        trust.init(trusted);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, trust.getTrustManagers(), null);
        return HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(15)).sslContext(context).build();
    }
}
