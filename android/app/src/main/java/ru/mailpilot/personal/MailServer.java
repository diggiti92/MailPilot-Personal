package ru.mailpilot.personal;

import com.sun.mail.imap.IMAPFolder;
import com.sun.mail.imap.IMAPMessage;
import com.sun.mail.imap.IMAPStore;
import com.sun.mail.imap.protocol.BASE64MailboxEncoder;
import com.sun.mail.imap.protocol.IMAPResponse;
import com.sun.mail.iap.Argument;
import com.sun.mail.iap.Response;
import com.sun.mail.smtp.SMTPTransport;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.LinkedHashMap;
import java.util.Properties;

import javax.activation.CommandMap;
import javax.activation.DataHandler;
import javax.activation.DataSource;
import javax.activation.MailcapCommandMap;
import javax.mail.Address;
import javax.mail.FetchProfile;
import javax.mail.Flags;
import javax.mail.Folder;
import javax.mail.MessageRemovedException;
import javax.mail.MessagingException;
import javax.mail.Multipart;
import javax.mail.SendFailedException;
import javax.mail.Session;
import javax.mail.UIDFolder;
import javax.mail.URLName;
import javax.mail.internet.ContentType;
import javax.mail.internet.InternetAddress;
import javax.mail.internet.MimeBodyPart;
import javax.mail.internet.MimeMessage;
import javax.mail.internet.MimeMultipart;
import javax.mail.internet.MimeUtility;
import javax.mail.search.HeaderTerm;

/** A single short-lived connection. Instances must only be used on their owning worker thread. */
public final class MailServer implements AutoCloseable {
    public static final class Message {
        public String folder = "", from = "", to = "", cc = "", subject = "", body = "",
                date = "", messageId = "", replyTo = "", inReplyTo = "", references = "";
        public long uid, uidValidity, timestamp, receivedAt;
        public boolean seen;
        public final List<Part> parts = new ArrayList<>();
    }

    public static final class Part {
        public final String name, type, section;
        public final long size;

        public Part(String name, String type, String section, long size) {
            this.name = name;
            this.type = type;
            this.section = section;
            this.size = size;
        }
    }

    public interface StreamSource {
        InputStream open() throws IOException;
    }

    public static final class FileData {
        public final String name, type;
        public final StreamSource source;

        public FileData(String name, String type, byte[] data) {
            this(name, type, () -> new ByteArrayInputStream(data));
        }

        /** The source is repeatable: SMTP transport and Sent-folder append each open it. */
        public FileData(String name, String type, StreamSource source) {
            this.name = name;
            this.type = type;
            this.source = source;
        }
    }

    public static final class DeliveredException extends IOException {
        DeliveredException(Exception cause) {
            super("Mail.ru принял письмо. Копию в «Отправленных» подтвердить не удалось. Повторно не отправляйте.", cause);
        }
    }

    public static final class UncertainDeliveryException extends IOException {
        UncertainDeliveryException(Exception cause) {
            super("Соединение прервалось во время отправки. Проверьте «Отправленные» перед повтором.", cause);
        }
    }

    private static final int PREVIEW_LIMIT = 48 * 1024;
    private static final int READER_LIMIT = 1024 * 1024;
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm")
            .withZone(ZoneId.of("Europe/Moscow"));
    private static boolean handlersReady;
    private final IMAPStore store;
    private final List<String> destinations = new ArrayList<>();
    private IMAPFolder active;

    public MailServer(String account, String password) throws MessagingException {
        Session session = session();
        store = new IMAPStore(session, new URLName("imaps", "imap.mail.ru", 993, null, null, null));
        try {
            store.connect("imap.mail.ru", 993, account, password);
        } catch (MessagingException failure) {
            close();
            throw failure;
        }
    }

    // Used by integration tests with an isolated loopback IMAP mailbox.
    MailServer(IMAPStore connected) { this.store = connected; }

    private static synchronized Session session() {
        if (!handlersReady) {
            // Also register handlers when small APK builders omit mailcap resources.
            MailcapCommandMap map = new MailcapCommandMap();
            String[][] handlers = {{"text/plain", "text_plain"}, {"text/html", "text_html"},
                    {"multipart/*", "multipart_mixed"}, {"message/rfc822", "message_rfc822"}};
            for (String[] handler : handlers) {
                map.addMailcap(handler[0] + ";; x-java-content-handler=com.sun.mail.handlers." + handler[1]);
            }
            CommandMap.setDefaultCommandMap(map);
            handlersReady = true;
        }
        Properties properties = new Properties();
        for (String protocol : new String[]{"imaps", "smtps"}) {
            String prefix = "mail." + protocol + ".";
            properties.setProperty(prefix + "ssl.enable", "true");
            properties.setProperty(prefix + "ssl.checkserveridentity", "true");
            properties.setProperty(prefix + "connectiontimeout", "15000");
            properties.setProperty(prefix + "timeout", "30000");
            properties.setProperty(prefix + "writetimeout", "30000");
        }
        properties.setProperty("mail.imaps.peek", "true");
        properties.setProperty("mail.imaps.fetchsize", "32768");
        properties.setProperty("mail.imaps.partialfetch", "true");
        properties.setProperty("mail.imaps.throwsearchexception", "true");
        properties.setProperty("mail.smtps.sendpartial", "false");
        properties.setProperty("mail.smtps.localhost", "mailpilot.local");
        return Session.getInstance(properties);
    }

    static boolean serviceFolder(String name) {
        return name != null && name.toLowerCase(Locale.ROOT).replaceAll("[\\s._-]","").contains("mailpilot");
    }

    private static void allowedFolder(String name) throws MessagingException {
        if (name == null || name.trim().isEmpty() || serviceFolder(name)
                || name.matches("(?s).*[\\r\\n\\x00].*")) {
            throw new MessagingException("Укажите рабочую папку.");
        }
    }

    /** Separate, opt-in channel. Never route a caller-supplied folder into service mail. */
    static final String TASK_FOLDER="_MailPilot_Tasks_Public_v2";
    static final int TASK_MAX_MIME=2*1024*1024;
    TaskChannel taskChannel() throws MessagingException {
        if(active!=null && active.isOpen())active.close(false);
        active=null;
        IMAPFolder folder=(IMAPFolder)store.getFolder(TASK_FOLDER);
        if(!folder.exists())throw new MessagingException("Сначала включите обмен задачами в MailPilot на ПК.");
        folder.open(Folder.READ_ONLY);
        try {return new TaskChannel(folder);}
        catch(MessagingException e){folder.close(false);throw e;}
    }

    static final class TaskChannel implements AutoCloseable {
        private final IMAPFolder folder;
        final long validity,next;
        private TaskChannel(IMAPFolder folder) throws MessagingException {
            this.folder=folder;
            validity=folder.getUIDValidity();
            next=folder.getUIDNext();
            if(validity<=0)throw new MessagingException("Сервер не подтвердил папку задач");
        }
        long latest(String subject) throws MessagingException,IOException {
            Argument args=new Argument();
            args.writeAtom("UNDELETED");
            args.writeAtom("SUBJECT");
            args.writeString(subject);
            long[] latest={0};
            folder.doCommand(protocol->{
                Response[] result=protocol.command("UID SEARCH",args);
                protocol.handleResult(result[result.length-1]);
                for(int i=0;i<result.length;i++) {
                    if(!(result[i] instanceof IMAPResponse))continue;
                    IMAPResponse line=(IMAPResponse)result[i];
                    if(!line.keyEquals("SEARCH"))continue;
                    long uid;
                    while((uid=line.readLong())>0)latest[0]=Math.max(latest[0],uid);
                    result[i]=null;
                }
                protocol.notifyResponseHandlers(result);
                return null;
            });
            return latest[0];
        }
        String read(long uid,String subject) throws Exception {
            IMAPMessage message=(IMAPMessage)required(folder,uid);
            message.setPeek(true);
            int size=message.getSize();
            if(size<=0||size>TASK_MAX_MIME)throw new IOException("Недопустимый размер пакета задач");
            byte[] data;
            try(InputStream stream=message.getMimeStream()) {data=readLimited(stream,TASK_MAX_MIME+1);}
            if(data.length>TASK_MAX_MIME)throw new IOException("Слишком большой пакет задач");
            MimeMessage envelope=new MimeMessage(Session.getInstance(new Properties()),new ByteArrayInputStream(data));
            if(!subject.equals(envelope.getHeader("Subject",","))||!envelope.isMimeType("text/plain"))
                throw new IOException("Не удалось подтвердить пакет задач");
            try(InputStream stream=envelope.getInputStream()) {
                return new String(readLimited(stream,TASK_MAX_MIME+1),StandardCharsets.US_ASCII);
            }
        }
        long append(String account,String subject,String body) throws Exception {
            if(!subject.matches("MPTasks2 [0-9a-f]{24} android"))throw new IOException("Неверная тема пакета задач");
            if(body.length()>TASK_MAX_MIME)throw new IOException("Слишком большой пакет задач");
            MimeMessage envelope=new MimeMessage(Session.getInstance(new Properties()));
            envelope.setFrom(new InternetAddress(account,true));
            envelope.setSubject(subject,"US-ASCII");
            envelope.setSentDate(new Date());
            envelope.setText(body,"US-ASCII");
            envelope.setHeader("Content-Transfer-Encoding","7bit");
            envelope.setFlag(Flags.Flag.SEEN,true);
            envelope.saveChanges();
            ByteArrayOutputStream data=new ByteArrayOutputStream();
            envelope.writeTo(data);
            if(data.size()>TASK_MAX_MIME)throw new IOException("Слишком большой пакет задач");
            // APPEND only, no SMTP, changes to prior messages, or expunge.
            com.sun.mail.imap.AppendUID[] appended=folder.appendUIDMessages(new javax.mail.Message[]{envelope});
            if(appended==null||appended.length!=1||appended[0]==null||appended[0].uidvalidity!=validity)return 0;
            return appended[0].uid;
        }
        @Override public void close() throws MessagingException {
            if(folder.isOpen())folder.close(false);
        }
    }

    private IMAPFolder select(String name) throws MessagingException {
        allowedFolder(name);
        if (active != null && active.isOpen() && active.getFullName().equals(name)) return active;
        if (active != null && active.isOpen()) active.close(false);
        active = (IMAPFolder) store.getFolder(name);
        active.open(Folder.READ_WRITE);
        return active;
    }

    public List<String> folders() throws MessagingException {
        List<String> names = new ArrayList<>();
        destinations.clear();
        for (Folder folder : store.getDefaultFolder().list("*")) {
            String name=folder.getFullName();
            if (serviceFolder(name) || (folder.getType() & Folder.HOLDS_MESSAGES)==0) continue;
            names.add(name);
            if (InboxRules.safeFolder(name) && folder instanceof IMAPFolder &&
                    InboxRules.ordinaryAttributes(((IMAPFolder)folder).getAttributes())) destinations.add(name);
        }
        return names;
    }

    List<String> ruleDestinations() { return new ArrayList<>(destinations); }

    void verifyRuleDestination(String name) throws MessagingException {
        if (!store.hasCapability("MOVE")) throw new MessagingException("Сервер не поддерживает перенос");
        folders();
        if (!destinations.contains(name)) throw new MessagingException("Папка недоступна для правил");
    }

    public void createFolder(String name) throws MessagingException {
        allowedFolder(name);
        Folder folder = store.getFolder(name);
        if (!folder.exists() && !folder.create(Folder.HOLDS_MESSAGES) && !folder.exists()) {
            throw new MessagingException("Mail.ru не создал папку.");
        }
    }

    public long uidValidity(String name) throws MessagingException {
        return select(name).getUIDValidity();
    }

    public void verify(String name, long expectedUidValidity) throws MessagingException {
        if (expectedUidValidity <= 0 || uidValidity(name) != expectedUidValidity) {
            throw new MessagingException("Папка изменилась на Mail.ru. Обновите список писем.");
        }
    }

    public long newestUid(String name) throws MessagingException {
        IMAPFolder folder = select(name);
        int count = folder.getMessageCount();
        return count == 0 ? 0 : folder.getUID(folder.getMessage(count));
    }

    public Map<Long, Boolean> flags(String name, List<Long> uids) throws MessagingException {
        IMAPFolder folder = select(name);
        Map<Long, Boolean> result = new LinkedHashMap<>();
        for (int start = 0; start < uids.size(); start += 300) {
            long[] ids = new long[Math.min(300, uids.size() - start)];
            for (int i = 0; i < ids.length; i++) ids[i] = uids.get(start + i);
            javax.mail.Message[] matches = folder.getMessagesByUID(ids);
            List<javax.mail.Message> present = new ArrayList<>();
            for (javax.mail.Message mail : matches) if (mail != null && !mail.isExpunged()) present.add(mail);
            if (present.isEmpty()) continue;
            FetchProfile profile = new FetchProfile();
            profile.add(FetchProfile.Item.FLAGS);
            folder.fetch(present.toArray(new javax.mail.Message[0]), profile);
            for (javax.mail.Message mail : present) {
                if (!mail.isExpunged()) result.put(folder.getUID(mail), mail.isSet(Flags.Flag.SEEN));
            }
        }
        return result;
    }

    private static int pageSize(int limit) {
        return Math.min(Math.max(0, limit), 500);
    }

    public List<Message> latest(String name, int limit) throws Exception {
        IMAPFolder folder = select(name);
        int count = folder.getMessageCount();
        return rows(folder, Math.max(1, count - pageSize(limit) + 1), count, true);
    }

    /** Returns the first current sequence number whose UID is >= target (or count+1). */
    private int lowerBound(IMAPFolder folder, long target, int count) throws MessagingException {
        if (count == 0 || target <= 1) return 1;
        if (target > 0xffff_ffffL) return count + 1;
        javax.mail.Message exact = folder.getMessageByUID(target);
        if (exact != null && !exact.isExpunged()) return exact.getMessageNumber();
        int low = 1, high = count + 1;
        while (low < high) {
            int middle = low + (high - low) / 2;
            if (folder.getUID(folder.getMessage(middle)) < target) low = middle + 1;
            else high = middle;
        }
        return low;
    }

    public List<Message> older(String name, long beforeUid, int limit) throws Exception {
        IMAPFolder folder = select(name);
        int last = lowerBound(folder, beforeUid, folder.getMessageCount()) - 1;
        return rows(folder, Math.max(1, last - pageSize(limit) + 1), last, true);
    }

    public List<Message> after(String name, long uid, int limit) throws Exception {
        IMAPFolder folder = select(name);
        int count = folder.getMessageCount();
        if (count == 0 || folder.getUID(folder.getMessage(count)) <= uid) return Collections.emptyList();
        int first = lowerBound(folder, uid + 1, count);
        return rows(folder, first, Math.min(count, first + pageSize(limit) - 1), false);
    }

    private List<Message> rows(IMAPFolder folder, int first, int last, boolean newestFirst) throws Exception {
        List<Message> result = new ArrayList<>();
        if (last < first) return result;
        javax.mail.Message[] messages = folder.getMessages(first, last);
        FetchProfile profile = new FetchProfile();
        profile.add(FetchProfile.Item.ENVELOPE);
        profile.add(FetchProfile.Item.CONTENT_INFO);
        profile.add(FetchProfile.Item.FLAGS);
        profile.add("In-Reply-To");
        profile.add("References");
        profile.add(UIDFolder.FetchProfileItem.UID);
        profile.add(IMAPFolder.FetchProfileItem.INTERNALDATE);
        folder.fetch(messages, profile);
        long validity = folder.getUIDValidity();
        for (int index = 0; index < messages.length; index++) {
            javax.mail.Message source = messages[newestFirst ? messages.length - 1 - index : index];
            if (!source.isExpunged()) {
                try {
                    result.add(readMessage(folder, validity, source, PREVIEW_LIMIT));
                } catch (MessageRemovedException removed) {
                    // Another device moved this message between the batch fetch and the body read.
                }
            }
        }
        return result;
    }

    public Message get(String name, long uid) throws Exception {
        IMAPFolder folder = select(name);
        return readMessage(folder, folder.getUIDValidity(), required(folder, uid), READER_LIMIT);
    }

    private static javax.mail.Message required(IMAPFolder folder, long uid) throws MessagingException {
        javax.mail.Message message = uid > 0 ? folder.getMessageByUID(uid) : null;
        if (message == null || message.isExpunged()) {
            throw new MessageRemovedException("Письмо перемещено или удалено. Обновите папку.");
        }
        return message;
    }

    private static String addresses(Address[] addresses) {
        if (addresses == null) return "";
        StringBuilder result = new StringBuilder();
        for (Address address : addresses) {
            if (result.length() > 0) result.append(", ");
            result.append(address instanceof InternetAddress ? ((InternetAddress) address).toUnicodeString() : address.toString());
        }
        return result.toString();
    }

    private static Message readMessage(IMAPFolder folder, long validity, javax.mail.Message source,
                                       int bodyLimit) throws Exception {
        IMAPMessage mail = (IMAPMessage) source;
        mail.setPeek(true);
        Message message = new Message();
        message.folder = folder.getFullName();
        message.uid = folder.getUID(mail);
        message.uidValidity = validity;
        message.seen = mail.isSet(Flags.Flag.SEEN);
        message.from = addresses(mail.getFrom());
        message.replyTo = addresses(mail.getReplyTo());
        message.to = addresses(mail.getRecipients(javax.mail.Message.RecipientType.TO));
        message.cc = addresses(mail.getRecipients(javax.mail.Message.RecipientType.CC));
        message.subject = nonNull(mail.getSubject());
        message.messageId = nonNull(mail.getMessageID());
        message.inReplyTo = nonNull(mail.getHeader("In-Reply-To", " "));
        message.references = nonNull(mail.getHeader("References", " "));
        if (message.references.length()>4096) message.references=message.references.substring(message.references.length()-4096);
        if (message.inReplyTo.length()>1024) message.inReplyTo=message.inReplyTo.substring(0,1024);
        Date time = mail.getReceivedDate();
        if (time!=null) message.receivedAt=time.getTime();
        if (time == null) time = mail.getSentDate();
        if (time != null) {
            message.timestamp = time.getTime();
            message.date = DATE.format(Instant.ofEpochMilli(message.timestamp));
        }
        message.body = extractBody(mail, message.parts, bodyLimit);
        return message;
    }

    static String extractBody(javax.mail.Part mail, List<Part> parts, int bodyLimit) throws Exception {
        StringBuilder body = new StringBuilder();
        inspect(mail, "", parts, body, bodyLimit, 0, new int[]{0});
        return body.toString().trim();
    }

    private static String nonNull(String value) { return value == null ? "" : value; }

    private static void inspect(javax.mail.Part node, String path, List<Part> parts, StringBuilder text,
                                int limit, int depth, int[] visited) throws Exception {
        if (depth > 30 || ++visited[0] > 512) return;
        ContentType ct;
        try { ct = new ContentType(node.getContentType()); }
        catch (javax.mail.internet.ParseException malformed) { ct = new ContentType("application/octet-stream"); }
        String type = ct.getBaseType().toLowerCase(Locale.ROOT);
        String name = nonNull(node.getFileName());
        try { name = MimeUtility.decodeText(name); } catch (IOException ignored) { }
        boolean file = !name.isEmpty() || "attachment".equalsIgnoreCase(node.getDisposition());
        if (type.startsWith("multipart/") && !file) {
            Multipart multi = (Multipart) node.getContent();
            boolean alternative = type.equals("multipart/alternative");
            StringBuilder best = new StringBuilder();
            boolean hasPlain = false;
            for (int i = 0; i < multi.getCount() && visited[0] <= 512; i++) {
                javax.mail.BodyPart child = multi.getBodyPart(i);
                if (alternative && hasPlain && child.isMimeType("text/html")) continue;
                StringBuilder target = alternative ? new StringBuilder() : text;
                inspect(child, path + "/" + i, parts, target, limit, depth + 1, visited);
                if (alternative && target.length() != 0 && (best.length() == 0 || child.isMimeType("text/plain"))) {
                    best = target;
                    hasPlain = child.isMimeType("text/plain");
                }
            }
            if (alternative) append(text, best.toString(), limit);
        } else if (type.equals("message/rfc822")) {
            // JavaMail exposes IMAP's nested BODYSTRUCTURE without fetching enclosed files.
            parts.add(new Part(name.isEmpty() ? "Пересланное письмо.eml" : name, type, path, node.getSize()));
            if (node.getDataHandler().getDataSource() instanceof javax.mail.internet.MimePartDataSource) {
                // Malformed/opaque attached EML; leave its binary content for an explicit open.
                return;
            }
            Object content = node.getContent();
            if (content instanceof javax.mail.Message) {
                javax.mail.Message original = (javax.mail.Message) content;
                append(text, "От: " + addresses(original.getFrom()) + "\nТема: " + nonNull(original.getSubject()), limit);
                inspect(original, path + "/m", parts, text, limit, depth + 1, visited);
            }
        } else if (!file && (type.equals("text/plain") || type.equals("text/html"))) {
            int remaining = limit - text.length();
            if (remaining > 0) {
                byte[] raw;
                try (InputStream input = node.getInputStream()) {
                    raw = readLimited(input, remaining);
                }
                Charset charset = StandardCharsets.UTF_8;
                try {
                    String encoding = ct.getParameter("charset");
                    if (encoding != null) charset = Charset.forName(MimeUtility.javaCharset(encoding));
                } catch (IllegalArgumentException unsupported) { }
                String section = new String(raw, charset);
                if (type.equals("text/html")) {
                    section = android.text.Html.fromHtml(section, android.text.Html.FROM_HTML_MODE_LEGACY).toString();
                }
                append(text, section, limit);
            }
        } else {
            parts.add(new Part(name.isEmpty() ? "Вложение" : name, type, path, node.getSize()));
        }
    }

    private static void append(StringBuilder text, String value, int limit) {
        value = value.trim();
        if (value.isEmpty() || text.length() >= limit) return;
        if (text.length() > 0) text.append('\n');
        text.append(value, 0, Math.min(value.length(), limit - text.length()));
    }

    private static byte[] readLimited(InputStream input, int maximum) throws IOException {
        ByteArrayOutputStream result = new ByteArrayOutputStream();
        byte[] buffer = new byte[8192];
        while (result.size() < maximum) {
            int n = input.read(buffer, 0, Math.min(buffer.length, maximum - result.size()));
            if (n == -1) break;
            result.write(buffer, 0, n);
        }
        return result.toByteArray();
    }

    public void attachment(String name, long uid, Part attachment, OutputStream target) throws Exception {
        javax.mail.Part node = required(select(name), uid);
        for (String step : attachment.section.split("/")) {
            if (step.isEmpty()) continue;
            Object content = node.getContent();
            if ("m".equals(step) && content instanceof javax.mail.Message) node = (javax.mail.Message) content;
            else if (content instanceof Multipart && step.matches("[0-9]+")) {
                node = ((Multipart) content).getBodyPart(Integer.parseInt(step));
            } else throw new FileNotFoundException("Вложение недоступно.");
        }
        try (InputStream input = node.getInputStream()) {
            byte[] buffer = new byte[32768];
            int n;
            while ((n = input.read(buffer)) != -1) target.write(buffer, 0, n);
        }
    }

    public void seen(String name, long uid, boolean read) throws MessagingException {
        IMAPFolder folder = select(name);
        required(folder, uid);
        setSeen(folder, uid, read);
    }

    private static void setSeen(IMAPFolder folder, long uid, boolean read) throws MessagingException {
        folder.doCommand(protocol -> {
            Argument args = new Argument();
            args.writeNumber(uid);
            args.writeAtom(read ? "+FLAGS" : "-FLAGS");
            Argument list = new Argument();
            list.writeAtom("\\Seen");
            args.writeArgument(list);
            protocol.simpleCommand("UID STORE", args);
            return null;
        });
    }

    public void move(String name, long uid, String destination) throws MessagingException {
        allowedFolder(destination);
        if (name.equals(destination)) return;
        IMAPFolder source = select(name);
        required(source, uid);
        if (!store.hasCapability("MOVE")) throw new MessagingException("Сервер не поддерживает перемещение письма.");
        Folder target = store.getFolder(destination);
        if (!target.exists()) throw new MessagingException("Папка назначения не найдена.");
        source.doCommand(protocol -> {
            Argument args = new Argument();
            args.writeNumber(uid);
            if (protocol.supportsUtf8()) args.writeString(destination, StandardCharsets.UTF_8);
            else args.writeString(BASE64MailboxEncoder.encode(destination));
            protocol.simpleCommand("UID MOVE", args);
            return null;
        });
    }

    public String sentFolder() throws MessagingException {
        String fallback = "";
        for (Folder folder : store.getDefaultFolder().list("*")) {
            for (String flag : ((IMAPFolder) folder).getAttributes()) {
                if (flag.equalsIgnoreCase("\\Sent")) return folder.getFullName();
            }
            if (folder.getName().equalsIgnoreCase("Sent") || folder.getName().equalsIgnoreCase("Отправленные")) {
                fallback = folder.getFullName();
            }
        }
        if (fallback.isEmpty()) throw new MessagingException("На сервере не найдена папка отправленных.");
        return fallback;
    }

    private static void safeHeader(String value) throws MessagingException {
        if (value != null && (value.indexOf('\r') >= 0 || value.indexOf('\n') >= 0 || value.indexOf('\0') >= 0)) {
            throw new MessagingException("Недопустимый перенос строки в адресе, теме или имени файла.");
        }
    }

    private static InternetAddress[] parseAddresses(String raw) throws MessagingException {
        safeHeader(raw);
        if (raw == null || raw.trim().isEmpty()) return new InternetAddress[0];
        InternetAddress[] values = InternetAddress.parse(raw, true);
        for (InternetAddress value : values) value.validate();
        return values;
    }

    static MimeMessage compose(Session session, String account, String to, String cc, String subject,
                               String body, List<FileData> files, String inReplyTo) throws Exception {
        MimeMessage outgoing = new MimeMessage(session);
        safeHeader(subject);
        safeHeader(inReplyTo);
        outgoing.setFrom(new InternetAddress(account, true));
        outgoing.setRecipients(javax.mail.Message.RecipientType.TO, parseAddresses(to));
        outgoing.setRecipients(javax.mail.Message.RecipientType.CC, parseAddresses(cc));
        if (outgoing.getAllRecipients() == null) throw new MessagingException("Добавьте адрес получателя.");
        outgoing.setSubject(nonNull(subject), "UTF-8");
        outgoing.setSentDate(new Date());
        if (inReplyTo != null && inReplyTo.matches("<[^<>\\s]+>")) {
            outgoing.setHeader("In-Reply-To", inReplyTo);
            outgoing.setHeader("References", inReplyTo);
        }
        if (files == null || files.isEmpty()) outgoing.setText(nonNull(body), "UTF-8");
        else {
            MimeMultipart multipart = new MimeMultipart();
            MimeBodyPart text = new MimeBodyPart();
            text.setText(nonNull(body), "UTF-8");
            multipart.addBodyPart(text);
            for (FileData file : files) {
                safeHeader(file.name);
                safeHeader(file.type);
                MimeBodyPart part = new MimeBodyPart();
                part.setDataHandler(new DataHandler(new DataSource() {
                    public InputStream getInputStream() throws IOException { return file.source.open(); }
                    public OutputStream getOutputStream() throws IOException { throw new IOException("Только чтение"); }
                    public String getContentType() { return file.type == null ? "application/octet-stream" : file.type; }
                    public String getName() { return file.name; }
                }));
                part.setFileName(file.name);
                part.setDisposition(javax.mail.Part.ATTACHMENT);
                multipart.addBodyPart(part);
            }
            outgoing.setContent(multipart);
        }
        outgoing.saveChanges();
        return outgoing;
    }

    static void transmit(SMTPTransport transport, MimeMessage outgoing) throws Exception {
        try {
            transport.sendMessage(outgoing, outgoing.getAllRecipients());
        } catch (SendFailedException rejected) {
            if (rejected.getValidSentAddresses() != null && rejected.getValidSentAddresses().length > 0)
                throw new UncertainDeliveryException(rejected);
            throw rejected;
        } catch (MessagingException unknown) {
            throw new UncertainDeliveryException(unknown);
        }
    }

    void archiveSent(MimeMessage outgoing) throws MessagingException {
        IMAPFolder sent = select(sentFolder());
        javax.mail.Message[] copies = sent.search(new HeaderTerm("Message-ID", outgoing.getMessageID()));
        if (copies.length == 0) {
            outgoing.setFlag(Flags.Flag.SEEN, true);
            sent.appendMessages(new javax.mail.Message[]{outgoing});
        }
    }

    public static void send(String account, String password, String to, String cc, String subject,
                            String body, List<FileData> files, String inReplyTo) throws Exception {
        Session session = session();
        MimeMessage outgoing = compose(session, account, to, cc, subject, body, files, inReplyTo);
        SMTPTransport transport = new SMTPTransport(session,
                new URLName("smtps", "smtp.mail.ru", 465, null, null, null));
        try {
            transport.connect("smtp.mail.ru", 465, account, password);
            transmit(transport, outgoing);
        } finally {
            try { transport.close(); } catch (MessagingException ignored) { }
        }
        try (MailServer server = new MailServer(account, password)) {
            server.archiveSent(outgoing);
        } catch (Exception savingCopy) {
            throw new DeliveredException(savingCopy);
        }
    }

    @Override public void close() {
        try {
            if (active != null && active.isOpen()) active.close(false);
        } catch (MessagingException ignored) { }
        try {
            store.close();
        } catch (MessagingException ignored) { }
    }
}
