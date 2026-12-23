package ru.mailpilot.personal;

import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InterruptedIOException;
import java.io.OutputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;
import java.util.Base64;
import java.util.Locale;
import javax.net.ssl.HttpsURLConnection;

/** Anonymous downloads. Neither IMAP credentials nor mailbox content are arguments. */
final class ReleaseFeed {
    static final String REPO = "https://github.com/diggiti92/MailPilot-Personal";
    static final String MANIFEST = REPO + "/releases/latest/download/update-v1.json";
    static final String BETA_MANIFEST =
        "https://raw.githubusercontent.com/diggiti92/MailPilot-Personal/main/channels/beta.json";
    static final String PUBLIC_KEY =
        "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEY8suYrebdxdqSMV3LxfikeOF3w++LH9UCyJwB/s3CKHPNEWhXTCWx4N2ARU2iRSKJ2Du+MflO37NQzFaW7UawA==";
    static final int MAX_FEED = 16384, MAX_APK = 96 * 1024 * 1024;
    private static final String PART = "(0|[1-9][0-9]{0,7})";
    private static final String VERSION = PART + "\\." + PART + "\\." + PART;
    final String version, hash, notes, envelope;
    final boolean beta;
    final int code, size;
    private ReleaseFeed(String version, int code, int size, String hash, boolean beta, String notes, String envelope) {
        this.version=version; this.code=code; this.size=size; this.hash=hash;
        this.beta=beta; this.notes=notes; this.envelope=envelope;
    }

    private static void require(boolean valid) throws IOException {
        if (!valid) throw new IOException("Отклонены некорректные данные обновления");
    }

    static ReleaseFeed decode(String text, String publicKey) throws Exception {
        require(text.length() <= MAX_FEED);
        JSONObject envelope = new JSONObject(text);
        byte[] body = Base64.getDecoder().decode(envelope.getString("payload"));
        byte[] signature = Base64.getDecoder().decode(envelope.getString("signature"));
        Signature verifier = Signature.getInstance("SHA256withECDSA");
        verifier.initVerify(KeyFactory.getInstance("EC").generatePublic(
            new X509EncodedKeySpec(Base64.getDecoder().decode(publicKey))));
        verifier.update(body);
        require(verifier.verify(signature));
        JSONObject metadata = new JSONObject(new String(body, StandardCharsets.UTF_8));
        require(Integer.valueOf(1).equals(metadata.get("schema")));
        require("MailPilot Personal".equals(metadata.get("product")));
        Object channel=metadata.has("channel") ? metadata.get("channel") : "stable";
        require("stable".equals(channel) || "beta".equals(channel));
        require(!metadata.has("notes") || metadata.get("notes") instanceof String);
        String notes=metadata.optString("notes","");
        require(notes.codePointCount(0,notes.length()) <= 600);
        String version = metadata.getString("version");
        require(version.matches(VERSION));
        JSONObject apk = metadata.getJSONObject("android");
        require(name(version).equals(apk.get("name")));
        require(apk.get("versionCode") instanceof Integer && apk.getInt("versionCode") > 0);
        require(apk.get("size") instanceof Integer && apk.getInt("size") > 0 && apk.getInt("size") <= MAX_APK);
        String hash = apk.getString("sha256");
        require(hash.matches("[0-9a-f]{64}"));
        return new ReleaseFeed(version, apk.getInt("versionCode"), apk.getInt("size"), hash,
            "beta".equals(channel), notes.trim(), text);
    }

    interface Source { String fetch(String url) throws Exception; }

    // The stable endpoint must never opt a user into beta. The beta endpoint may
    // mirror a stable release when the publisher has no newer test build.
    static ReleaseFeed latest(boolean includeBeta, String publicKey, Source source) throws Exception {
        ReleaseFeed stable=null;
        try {
            ReleaseFeed candidate=decode(source.fetch(MANIFEST),publicKey);
            require(!candidate.beta);
            stable=candidate;
        } catch (Exception failure) {
            if (!includeBeta || Thread.currentThread().isInterrupted()) throw failure;
        }
        if (!includeBeta) return stable;
        if (Thread.currentThread().isInterrupted()) throw new InterruptedIOException();
        try {
            ReleaseFeed extra=decode(source.fetch(BETA_MANIFEST),publicKey);
            if (stable==null || extra.newer(stable.version,stable.code)) return extra;
        } catch (Exception failure) {
            if (stable==null || Thread.currentThread().isInterrupted()) throw failure;
        }
        return stable;
    }

    boolean newer(String current, long installedCode) {
        if (code <= installedCode || current == null || !current.matches(VERSION)) return false;
        String[] want=version.split("\\."), have=current.split("\\.");
        for (int i=0; i<3; i++) {
            int compare = Integer.compare(Integer.parseInt(want[i]),Integer.parseInt(have[i]));
            if (compare!=0) return compare>0;
        }
        return false;
    }

    private static String name(String version) { return "MailPilot-Android-"+version+".apk"; }
    String downloadUrl() { return REPO+"/releases/download/v"+version+"/"+name(version); }

    static boolean permitted(URI target) {
        if (!"https".equals(target.getScheme()) || target.getUserInfo()!=null || target.getFragment()!=null ||
            (target.getPort()!=-1 && target.getPort()!=443) || target.getHost()==null) return false;
        switch (target.getHost().toLowerCase(Locale.ROOT)) {
            case "raw.githubusercontent.com": return BETA_MANIFEST.equals(target.toString());
            case "github.com":
                return target.getRawPath().startsWith("/diggiti92/MailPilot-Personal/releases/");
            case "release-assets.githubusercontent.com":
            case "objects.githubusercontent.com":
            case "github-releases.githubusercontent.com": return true;
            default: return false;
        }
    }

    private static HttpsURLConnection open(String url, int max) throws IOException {
        URI target = URI.create(url);
        for (int i=0; i<5; i++) {
            require(permitted(target));
            HttpsURLConnection c=(HttpsURLConnection)target.toURL().openConnection();
            boolean keep=false;
            try {
                c.setInstanceFollowRedirects(false);
                c.setUseCaches(false);
                c.setConnectTimeout(12000);
                c.setReadTimeout(20000);
                c.setRequestProperty("Accept-Encoding","identity");
                c.setRequestProperty("User-Agent","MailPilot-Personal-Android");
                int status=c.getResponseCode();
                if (status==200) {
                    require(c.getContentLengthLong()<=max);
                    keep=true;
                    return c;
                }
                require(status==301 || status==302 || status==303 || status==307 || status==308);
                String location=c.getHeaderField("Location");
                require(location!=null && !location.isEmpty());
                target=target.resolve(location);
            } finally { if (!keep) c.disconnect(); }
        }
        throw new IOException("Слишком много перенаправлений");
    }

    static String fetch(String url) throws Exception {
        require(MANIFEST.equals(url) || BETA_MANIFEST.equals(url));
        HttpsURLConnection c=open(url,MAX_FEED);
        try (InputStream in=c.getInputStream()) {
            ByteArrayOutputStream buffer=new ByteArrayOutputStream();
            copy(in,buffer,MAX_FEED,null);
            return new String(buffer.toByteArray(),StandardCharsets.UTF_8);
        } finally { c.disconnect(); }
    }

    void download(OutputStream destination) throws Exception {
        HttpsURLConnection c=open(downloadUrl(),size);
        try (InputStream in=c.getInputStream()) {
            copy(in,destination,size,hash);
        } finally { c.disconnect(); }
    }

    void verify(InputStream apk) throws Exception { copy(apk,null,size,hash); }

    static void copy(InputStream from, OutputStream to, int limit, String expected) throws Exception {
        MessageDigest sha=MessageDigest.getInstance("SHA-256");
        byte[] chunk=new byte[32768];
        int total=0;
        long start=System.nanoTime();
        for (int n; (n=from.read(chunk))!=-1;) {
            if (Thread.currentThread().isInterrupted() || System.nanoTime()-start>300_000_000_000L)
                throw new InterruptedIOException();
            total+=n;
            require(total<=limit);
            sha.update(chunk,0,n);
            if (to!=null) to.write(chunk,0,n);
        }
        if (expected!=null) {
            require(total==limit);
            StringBuilder hex=new StringBuilder(64);
            for (byte b : sha.digest()) hex.append(String.format(Locale.ROOT,"%02x",b&255));
            require(hex.toString().equals(expected));
        }
    }
}
