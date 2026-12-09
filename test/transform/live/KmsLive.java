import java.util.Arrays;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

import io.changekeep.transforms.Kms;

/** Opens a wrapped key with a running key service and compares it with the expected key. Used by test/transform/kms.sh. */
public class KmsLive {
    public static void main(String[] args) {
        Map<String, String> settings = new HashMap<>();
        for (int i = 3; i < args.length; i++) {
            settings.put(args[i].substring(0, args[i].indexOf('=')), args[i].substring(args[i].indexOf('=') + 1));
        }
        byte[] opened = new Kms(settings, System::getenv).open("CK_PII_KEY", args[2]);
        if (!Arrays.equals(opened, Base64.getDecoder().decode(args[1]))) {
            throw new AssertionError(args[0] + ": the opened key is not the expected one");
        }
        System.out.println(args[0] + ": key opened");
    }
}
