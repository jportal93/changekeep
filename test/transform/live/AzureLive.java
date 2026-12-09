import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

import com.sun.net.httpserver.HttpServer;

import io.changekeep.transforms.Kms;

/**
 * Opens a key wrapped by a running Key Vault API. The sign-in is answered by a stand-in, because the emulator
 * has no sign-in service. Used by test/transform/kms.sh.
 */
public class AzureLive {
    public static void main(String[] args) throws Exception {
        HttpServer signIn = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        signIn.createContext("/", exchange -> {
            byte[] out = "{\"access_token\": \"emulator-token\"}".getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(200, out.length);
            exchange.getResponseBody().write(out);
            exchange.close();
        });
        signIn.start();
        Map<String, String> environment = Map.of("AZURE_TENANT_ID", "tenant", "AZURE_CLIENT_ID", "client", "AZURE_CLIENT_SECRET", "secret",
                "AZURE_AUTHORITY_HOST", "http://127.0.0.1:" + signIn.getAddress().getPort());
        Map<String, String> settings = new HashMap<>(Map.of("kms.provider", "azure", "kms.azure.vaultUrl", args[1], "kms.azure.key", args[2]));
        try {
            byte[] expected = Base64.getDecoder().decode(args[3]);
            for (int i = 4; i < args.length; i++) {
                String wrapped = args[i].replace('|', ' ');
                boolean opened;
                try {
                    opened = Arrays.equals(new Kms(settings, environment::get).open("CK_PII_KEY", wrapped), expected);
                }
                catch (RuntimeException e) {
                    System.out.println(args[0] + ", form " + (i - 3) + ": refused (" + e.getMessage().replaceAll("CK_PII_KEY", "the key") + ")");
                    continue;
                }
                if (!opened) {
                    throw new AssertionError(args[0] + ": the opened key is not the expected one");
                }
                System.out.println(args[0] + ", form " + (i - 3) + ": key opened");
            }
        }
        finally {
            signIn.stop(0);
        }
    }
}
