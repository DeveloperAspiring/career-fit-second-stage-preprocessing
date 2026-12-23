import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;

import kr.dartbatch.common.PrimaryMessage;
import kr.dartbatch.secondary.SecondaryMessage;

/** Test only. No SQL or master state transitions. */
public final class MasterPeer {
    private PrimaryMessage primary;
    private SecondaryMessage secondary;
    private final Map<String, SecondaryMessage> reports = new HashMap<>();

    private static Map<String, Object> accepted(Map<String, Object> report, String hash) {
        var receipt = new HashMap<String, Object>();
        for (String k : new String[]{"version","stage","messageId","taskId","attemptId",
                                     "workerId","leaseEpoch","inputHash"})
            receipt.put(k, report.get(k));
        receipt.put("type", "RECEIPT");
        receipt.put("decision", "ACCEPTED");
        receipt.put("reportHash", hash);
        return receipt;
    }

    private byte[] handle(String mode, byte[] raw) {
        if (mode.equals("P")) {
            var msg = PrimaryMessage.decode(raw);
            if (msg.kind() == PrimaryMessage.Kind.ASSIGN) {
                primary = PrimaryMessage.create(msg.fields());
                return primary.encode();
            }
            msg.requireReportFor(primary);
            var ack = PrimaryMessage.create(accepted(msg.fields(), msg.payloadHash()));
            ack.requireReceiptFor(msg);
            return ack.encode();
        }
        var msg = SecondaryMessage.decode(raw);
        if (mode.equals("E")) return msg.encode();
        if (msg.kind() == SecondaryMessage.Kind.ASSIGN) {
            secondary = SecondaryMessage.create(msg.fields());
            return secondary.encode();
        }
        msg.requireReportFor(secondary);
        var key = msg.fields().get("workerId") + "/" + msg.fields().get("messageId");
        var previous = reports.putIfAbsent(key, msg);
        if (previous != null) msg.isReplayOf(previous);
        var ack = SecondaryMessage.create(accepted(msg.fields(), msg.payloadHash()));
        ack.requireReceiptFor(msg);
        return ack.encode();
    }

    public static void main(String[] args) throws Exception {
        var peer = new MasterPeer();
        var in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        String line;
        while ((line = in.readLine()) != null) {
            try {
                var raw = line.substring(2).getBytes(StandardCharsets.UTF_8);
                var result = peer.handle(line.substring(0, 1), raw);
                System.out.println(new String(result, StandardCharsets.UTF_8));
            } catch (PrimaryMessage.Invalid | SecondaryMessage.Invalid ex) {
                System.out.println(ex.getMessage());
            }
        }
    }
}
