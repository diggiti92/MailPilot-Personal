package ru.mailpilot.personal;

import java.time.DateTimeException;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Local interpretation of a decoded message and its accompanying document. */
public final class MailRules {
    private MailRules() {}

    public static final String NO_PROJECT = "Без объекта", MIXED = "Смешанное";
    public static final String REVIEW = "Проверка РД", APPROVED = "Утверждённая РД";
    public static final String COMMISSION = "Комиссия", MEETING = "Совещание", INFO = "Информация";
    private static final Locale RU = new Locale("ru");
    private static final int TEXT_LIMIT = 240000;

    public static final class Result {
        public final String project, contractor, originalNumber, originalDate, originalSender, code, revision;
        public final String category, summary, action, dueDate, eventDate, eventTime;
        public final boolean review, invitation;

        private Result(String project, String contractor, String originalSender, String[] document, Labels sets, String category,
                       String summary, String action, String dueDate, String[] event) {
            this.project = project;
            this.contractor = contractor;
            this.originalSender = originalSender;
            this.originalNumber = document[0];
            this.originalDate = document[1];
            this.code = sets.codes();
            this.revision = sets.singleRevision();
            this.category = category;
            this.summary = summary;
            this.action = action;
            this.dueDate = dueDate;
            this.eventDate = event[0];
            this.eventTime = event[1];
            this.review = REVIEW.equals(category);
            this.invitation = COMMISSION.equals(category) || MEETING.equals(category);
        }
    }

    private static Pattern rx(String expression) {
        return Pattern.compile(expression, Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    }
    private static boolean has(Pattern pattern, String value) { return pattern.matcher(value).find(); }
    private static String bounded(String value) {
        if (value == null) return "";
        String limited = value.length() > TEXT_LIMIT ? value.substring(0, TEXT_LIMIT) : value;
        return limited.replace("\r\n","\n").replace('\r', '\n').replace('\u00a0', ' ').replace('‐','-').replace('‑','-')
                .replace('–','-').replace('—','-').replace('−','-');
    }
    private static String flat(String value) { return value.replaceAll("\\s+", " ").trim(); }
    private static final Pattern PREFIX = rx("^(?:(?:re|aw|fw(?:d)?(?:\\[\\d+\\])?|ответ|переслано|пересылка)\\s*:\\s*)+");
    private static final Pattern REPLY = rx("^\\s*(?:re|aw|ответ)\\s*:");
    private static final Pattern FWD = rx("^\\s*(?:fw(?:d)?(?:\\[\\d+\\])?|пересылка|переслано)\\s*:");
    private static final Pattern FORWARD_MARK = rx("^[-_\\s]*(?:begin forwarded message|forwarded message|пересылаемое (?:письмо|сообщение)|пересланное сообщение|перенаправленное сообщение)[:\\s_-]*$");
    private static final Pattern REPLY_MARK = rx("^[-_\\s]*(?:original message|исходное сообщение)[:\\s_-]*$|^on .+wrote\\s*:$|^.{1,160}\\d{1,2}[:.]\\d{2}.{0,140}пишет\\s*:$");
    private static final Pattern HEAD = rx("^(from|от кого|отправитель|от|subject|тема|to|кому|cc|копия|sent|date|дата(?: отправки)?|отправлено)\\s*:\\s*(.*)$");
    private static final Pattern FROM = rx("^(?:from|от кого|отправитель|от)$");
    private static final Pattern TOPIC = rx("^(?:subject|тема)$");
    private static final Pattern PROJECT_FIELD = rx("(?m)^[ \\t]*(?:объект|проект|project)[ \\t]*:[ \\t]*([^\\r\\n]+)$");

    static boolean validProject(String name) {
        if (name==null || name.length()>80 || name.trim().isEmpty()) return false;
        boolean visible=false;
        for (int i=0;i<name.length();i++) {
            char c=name.charAt(i);
            if(Character.isISOControl(c))return false;
            if(!Character.isWhitespace(c) && !Character.isSpaceChar(c))visible=true;
        }
        return visible && java.nio.charset.StandardCharsets.UTF_8.newEncoder().canEncode(name);
    }

    /** A project is a user-provided field. Never infer one from a sender, path or document ID. */
    private static String project(Scope scope,String pdf) {
        String result=NO_PROJECT;
        String[] sources={scope.subject,scope.body,pdf};
        for(int i=0;i<sources.length;i++) {
            if(i==2 && scope.originalFound && !NO_PROJECT.equals(result))break;
            Matcher field=PROJECT_FIELD.matcher(sources[i]);
            while(field.find()) {
                String label=field.group(1).trim().replaceAll("^[«»\"“”]+|[«»\"“”]+$","").trim();
                if(!validProject(label) || NO_PROJECT.equals(label))continue;
                if(NO_PROJECT.equals(result))result=label;
                else if(!label.equalsIgnoreCase(result))return MIXED;
            }
        }
        return result;
    }

    private static final class Scope {
        String subject, sender, body;
        boolean originalFound;
        Scope(String subject, String sender, String body) {
            this.subject = subject.trim(); this.sender = sender.trim();
            String[] lines = body.split("\\n");
            StringBuilder current = new StringBuilder();
            boolean reply = has(REPLY, subject), forwarded = has(FWD, subject), marked = false;
            for (int i = 0; i < lines.length; i++) {
                String line = lines[i].trim();
                if (has(FORWARD_MARK, line) || has(REPLY_MARK, line)) {
                    if (reply || (has(REPLY_MARK,line) && !forwarded)) break;
                    marked = true;
                    continue;
                }
                if (line.startsWith(">")) {
                    if (!marked) continue;
                    line = line.replaceFirst("^>\\s?", "");
                }
                Matcher start = HEAD.matcher(line);
                if (start.matches() && has(FROM, start.group(1))) {
                    String original = start.group(2), title = "";
                    int j = i + 1, count = 1;
                    for (; j < lines.length && j <= i + 12; j++) {
                        String next = lines[j].trim().replaceFirst("^>\\s?", "");
                        if (next.isEmpty()) break;
                        Matcher header = HEAD.matcher(next);
                        if (!header.matches()) break;
                        if (has(TOPIC, header.group(1))) title = header.group(2);
                        count++;
                    }
                    if (count >= 2 || marked) {
                        if (reply) break;
                        current.setLength(0);
                        this.sender = original;
                        originalFound = true;
                        if (!title.isEmpty()) this.subject = title;
                        reply = has(REPLY,this.subject);
                        marked = false;
                        forwarded = has(FWD,this.subject);
                        i = j - 1;
                        continue;
                    }
                }
                current.append(line).append('\n');
            }
            this.body = current.toString().trim();
        }
    }

    private static final String COMPANY = "(ООО|ПАО|ЗАО|ОАО|НАО|АО|ФГУП|ГУП|МУП)\\s+"
            + "(?:[«\"“]([^»\"”\\n]{1,100})[»\"”]|([\\p{L}\\d-]{2,80}))";
    private static final Pattern FROM_COMPANY = rx("^(?:письмо\\s+)?от\\s+" + COMPANY), SENDER_COMPANY = rx("^" + COMPANY + "\\s*(?:<[^>]*>)?\\s*$");
    private static final Pattern CONTRACT_COMPANY = rx(COMPANY + "\\s*\\(далее\\s*[-–—,]?\\s*подрядчик\\b");
    private static final Pattern LETTER_NUMBER = rx("(?:\\bисх(?:одящ\\p{L}*)?\\s*[.:]?\\s*(?:(?:номер|№|#|no\\.?|n°)\\s*[:.]?\\s*)?|^\\s*(?:письмо\\s+)?№\\s*|^\\s*(?=\\d{2,8}\\s+от\\s+\\d))([\\p{L}\\d]+(?:[/.-][\\p{L}\\d]+){0,6})");
    private static final Pattern REFERENCE = rx("(?:\\bв\\s+ответ\\s+на|\\bна\\s+письм\\p{L}*|\\bваш\\p{L}*\\s+(?:письм\\p{L}*)?)[^.;!?\\n]{0,120}$");
    private static final Pattern DATE_AFTER = rx("^\\s*[,;]?\\s*от\\s+[«\"(]?(\\d{1,2})[»\") ]*([./]|\\s|(?=\\p{L}))(\\d{1,2}|\\p{L}{3,10})[./\\s]+(20\\d{2}|\\d{2})(?!\\d)");
    private static final List<String> MONTHS = Arrays.asList("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря");
    private static String company(Scope scope, String pdf) {
        Matcher[] choices = {FROM_COMPANY.matcher(PREFIX.matcher(scope.subject).replaceFirst("")),
                SENDER_COMPANY.matcher(scope.sender), CONTRACT_COMPANY.matcher(pdf)};
        for (Matcher choice: choices) if (choice.find()) {
            String name = choice.group(2) != null ? choice.group(2) : choice.group(3);
            return choice.group(1).toUpperCase(RU) + " «" + flat(name) + "»";
        }
        return "";
    }
    private static String iso(String d, String m, String y) {
        try {
            int month = Character.isDigit(m.charAt(0)) ? Integer.parseInt(m) : MONTHS.indexOf(m.toLowerCase(RU)) + 1;
            int year = Integer.parseInt(y);
            return LocalDate.of(year < 100 ? year+2000 : year,month,Integer.parseInt(d)).toString();
        } catch (DateTimeException | NumberFormatException ex) { return ""; }
    }
    private static String[] document(Scope scope, String pdf) {
        String subject = has(REPLY,scope.subject) ? "" : PREFIX.matcher(scope.subject).replaceFirst("");
        for (String source : Arrays.asList(subject, pdf, scope.body)) {
            Matcher m = LETTER_NUMBER.matcher(source);
            while (m.find()) {
                if (!m.group(1).matches(".*\\d.*") || has(REFERENCE,source.substring(Math.max(0,m.start()-130),m.start()))) continue;
                Matcher date = DATE_AFTER.matcher(source.substring(m.end(),Math.min(source.length(),m.end()+60)));
                String n=m.group(1);
                return new String[]{n, date.find() ? iso(date.group(1),date.group(3),date.group(4)) : ""};
            }
        }
        return new String[]{"",""};
    }

    private static final String RD = "(?:\\bрд\\b|рабоч\\p{L}*\\s+документац\\p{L}*)";
    private static final String TARGET = "на\\s+(?:повторн\\p{L}*\\s+)?(?:проверку|рассмотрение|согласование|утверждение)\\b";
    private static final Pattern RD_TERM = rx(RD), REVIEW_TARGET = rx(TARGET);
    private static final Pattern REQUEST = rx("\\b(?:прошу|просим|просьба|необходимо|требуется)\\s+(?:вас\\s+)?(?:повторно\\s+)?(?:проверить|согласовать|рассмотреть|утвердить)\\b|\\b(?:проверьте|согласуйте|рассмотрите|утвердите)\\b");
    private static final Pattern DELIVERY = rx("\\b(?:направля|переда|представля|высыла|прилага)(?:ю|ем|ется|ются)\\b|\\b(?:передан|представлен|направлен|выслан)[аыо]?\\b");
    private static final Pattern NON_REQUEST = rx("\\b(?:напомина\\p{L}*|ранее|не\\s+(?:прос\\p{L}*|следует|надо|направ\\p{L}*|провер\\p{L}*|рассм\\p{L}*)|отзываем|отменяем|срок\\s+проверки|статус\\s+рассмотрения|проверить\\s+(?:прилагаем\\p{L}*\\s+)?результат\\p{L}*|(?:направляем|направляю)\\s+(?:вам\\s+)?(?:информаци\\p{L}*|результат\\p{L}*|замечани\\p{L}*|ответ\\p{L}*\\s+на\\s+замечания)|(?:на\\s+согласование|на\\s+проверку)\\s+(?:представлены\\s+|направлены\\s+)?ответы\\s+на\\s+замечания)\\b");
    private static final Pattern APPROVED_TERM = rx("\\b(?:утвержд[её]нн\\p{L}*\\s+(?:комплект\\p{L}*\\s+)?"+RD+"|"+RD+"\\s+утвержден[аы]?\\b|согласованн\\p{L}*.{0,80}проштампованн\\p{L}*.{0,80}(?:к|в)\\s+производств\\p{L}*\\s+работ)");
    private static final Pattern COMM = rx("\\b(?:комисси\\p{L}*|освидетельствовани\\p{L}*|вызов\\s+(?:строительн\\p{L}*|геодезическ\\p{L}*))");
    private static final Pattern MEET = rx("\\b(?:совещан\\p{L}*|вкс|план[её]рк\\p{L}*|видеоконференц\\p{L}*)\\b");
    private static final Pattern EVENT_ACTIVE = rx("\\b(?:приглаша\\p{L}*|приглашени\\p{L}*|явка|вызов|принять\\s+участие|присутствовать|состоится|проводим|переносится|назначен\\p{L}*)\\b");
    private static final Pattern EVENT_PAST = rx("\\b(?:протокол|результаты\\s+(?:комиссии|совещания)|отмен\\p{L}*|не\\s+состоится|состоял\\p{L}*|итоги\\s+(?:комиссии|совещания))\\b");
    private static final Pattern APPENDIX = rx("\\b(?:и\\s+(?:ответы|таблиц\\p{L}*)\\s+на\\s+замечания|а\\s+также\\s+ответы\\s+на\\s+замечания|приложения\\s*:)");
    private static String[] clauses(String source) {
        return source.split("\\n\\s*\\n|(?<=[!?;])\\s+|(?<=\\.)\\s+(?=[А-ЯЁA-Z][а-яёa-z]{2,}\\s)");
    }

    private static final Pattern CODE = rx("(?<![\\p{L}\\d./-])(?:\\d{4,12}(?:\\s*-\\s*[\\p{L}\\d]{1,12}){2,5}(?:(?:\\.[\\p{L}\\d]{1,12})|(?:\\s*\\.\\s+(?-i:[А-ЯЁA-Z\\d]{1,12})){1}){0,4}|[\\p{L}\\d]{1,12}(?:[-./][\\p{L}\\d]{1,12}){1,6}|[а-яё]{1,5}\\d{1,3})(?![\\p{L}\\d/-])");
    private static final Pattern REV = rx("^[\\s,;:._()\\[\\]«»-]*(?:ревизия|ревизии|рев\\.?|редакция|ред\\.?|revision|rev\\.?)[\\s.:_№#-]*(\\d{1,4}(?:\\.\\d{1,4}){0,2}[а-яa-z]?)(?![\\p{L}\\d])");
    private static final Pattern CODE_LEAD = rx("(?:\\bшифр|\\bкомплект(?:а|ом)?(?:\\s+рд)?|\\bрд|\\bкод(?:\\s+рд)?|\\bобозначение)\\s*[:№#(«\"]?\\s*$");
    private static final Pattern ANNEX = rx("\\b(?:прил(?:ожение)?|annex|appendix)\\s*[./_№ -]*\\s*\\d+(?:\\.\\d+)*");
    private static final Pattern FILE_EXT = rx("\\.(?:pdf|docx?|dwg|ifc|jpe?g|png|rar|zip|7z|xlsx?|rtf|txt)$");
    private static final Pattern NON_CODE = rx("^(?:ПРИЛ|ИСХ|ВХ|ГОСТ|СНИП|СП[-./]|ФЗ[-./]|ПИСЬМО|ТОМ|РЕВ|ПРОЕКТ|СХЕМА|ПРИГЛАШЕНИЕ)|(?:MAIL\\.RU)$");
    private static final class Labels {
        final Map<String, Set<String>> versions = new LinkedHashMap<>();
        String codes() { return String.join(", ",versions.keySet()); }
        String singleRevision() {
            if (versions.size()!=1) return "";
            Set<String> values=versions.values().iterator().next();
            return values.size()==1 ? values.iterator().next() : "";
        }
        String description() {
            List<String> values = new ArrayList<>();
            for (Map.Entry<String,Set<String>> entry: versions.entrySet()) {
                String label = entry.getKey();
                if (entry.getValue().size()==1) label += " · ревизия " + entry.getValue().iterator().next();
                values.add(label);
            }
            return String.join(", ",values);
        }
        void collect(String value, boolean file) {
            String text = flat(ANNEX.matcher(value).replaceAll(" "));
            Matcher m=CODE.matcher(text);
            while (m.find() && versions.size()<24) {
                String original=m.group().replaceAll("\\s+", ""), code=original.toUpperCase(RU);
                if (!hasDigitAndLetter(code) || has(NON_CODE,code)) continue;
                String prefix=text.substring(Math.max(0,m.start()-40),m.start());
                if (prefix.matches("(?iu).*(?:исх|вх|№|письм[а-яё]*|договор[а-яё]*)[\\s.:№]*$")) continue;
                Matcher rev=REV.matcher(text.substring(m.end(),Math.min(text.length(),m.end()+42)));
                boolean revision=rev.find();
                boolean longCode = code.matches("^\\d{4,12}-.*");
                boolean shortCode = code.matches("^[А-ЯЁ]{1,5}[./-]?\\d+(?:\\.\\d+)*$");
                if (!longCode && !has(CODE_LEAD,prefix) && !(shortCode && (revision || file && original.equals(code)))) continue;
                Set<String> revs=versions.get(code);
                if (revs==null) { revs=new LinkedHashSet<>(); versions.put(code,revs); }
                if (revision) revs.add(rev.group(1).toUpperCase(RU));
            }
        }
    }
    private static boolean hasDigitAndLetter(String value) {
        boolean digit=false, letter=false;
        for (int i=0;i<value.length();i++) {
            digit |= Character.isDigit(value.charAt(i)); letter |= Character.isLetter(value.charAt(i));
        }
        return digit && letter;
    }
    private static final Pattern SKIP_LINE = rx("^(?:добры[йе]\\s+(?:день|вечер|утро)|здравствуй\\p{L}*|с\\s+уважением|просим\\s+(?:вас\\s+)?направить\\s+в\\s+работу|отправлено\\s+(?:из|с)\\s+|sent from|https?://|(?:тел\\.|моб\\.|e-?mail)\\s*[:.]).*|^[А-ЯЁ][а-яё]+\\s+[А-ЯЁ][а-яё]+[.!]?$");
    private static String readable(String subject, String body) {
        for (String line:body.split("\\n")) {
            String text=flat(line);
            if (text.length()>=18 && !has(SKIP_LINE,text) && !HEAD.matcher(text).matches()) {
                return text.length()>210 ? text.substring(0,207)+"…" : text;
            }
        }
        String title=PREFIX.matcher(subject).replaceFirst("").trim();
        return title.isEmpty() || has(SKIP_LINE,title) ? "Информационное письмо" : title;
    }
    private static final Pattern EVENT_DATE = rx("(?<![\\p{L}\\d./-])(\\d{1,2})[./ ](\\d{1,2}|января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря)(?:[./ ](20\\d\\d|\\d\\d))?(?![\\d./-])");
    private static final Pattern TIME = rx("(?<![\\d.:-])([01]?\\d|2[0-3])(?::|(?<=\\bв\\s\\d\\d)-)([0-5]\\d)(?!\\d|[.-]\\d)");
    private static String[] event(String text,LocalDate received) {
        String date="", time=""; int best=-1;
        for (String line : text.split("\\n")) {
            if (has(LETTER_NUMBER,line) || has(REFERENCE,line)) continue;
            Matcher m=EVENT_DATE.matcher(line);
            while(m.find()) {
                String prefix=line.substring(0,m.start());
                if (prefix.matches("(?iu).*(?:\\bдо|\\bот|не позднее)\\s*$")) continue;
                int rank = has(COMM,line)||has(MEET,line)||has(EVENT_ACTIVE,line) ? 2 : 1;
                String year=m.group(3);
                if (year==null && received==null) continue;
                if(year==null) {
                    String month = m.group(2);
                    int num = Character.isDigit(month.charAt(0))?Integer.parseInt(month):MONTHS.indexOf(month.toLowerCase(RU))+1;
                    year=String.valueOf(received.getYear() + (received.getMonthValue()>=11 && num<=2 ? 1 : 0));
                }
                String candidate=iso(m.group(1),m.group(2),year);
                if (candidate.isEmpty() || rank<best) continue;
                if (rank==best && !date.equals(candidate)) { date=""; time=""; continue; }
                date=candidate; best=rank; Matcher hour=TIME.matcher(line);
                if(hour.find()) time=String.format(Locale.ROOT,"%02d:%s",Integer.parseInt(hour.group(1)),hour.group(2));
            }
        }
        if (!date.isEmpty() && time.isEmpty()) {
            Matcher m=TIME.matcher(text);
            if (m.find()) {
                String first=String.format(Locale.ROOT,"%02d:%s",Integer.parseInt(m.group(1)),m.group(2));
                if (!m.find()) time=first;
            }
        }
        return new String[]{date,time};
    }

    public static Result analyze(String subject,String sender,String body,List<String> attachmentNames,
                                 String attachmentText,long receivedMillis) {
        Scope scope = new Scope(bounded(subject), bounded(sender), bounded(body).replaceAll("\\n{3,}","\n\n"));
        String pdf = bounded(attachmentText).replaceAll("(?m)^\\s*>[^\\n]*","");
        LocalDate received = receivedMillis>0 ? Instant.ofEpochMilli(receivedMillis).atZone(ZoneId.of("Europe/Moscow")).toLocalDate() : null;
        List<String> names = attachmentNames == null ? Collections.emptyList() : attachmentNames;
        String source = scope.body + "\n" + pdf;
        String active = APPENDIX.split(source,2)[0];
        String topic = PREFIX.matcher(scope.subject).replaceFirst("");
        boolean reply = has(REPLY,scope.subject);
        boolean rd = has(RD_TERM,active) || has(RD_TERM,topic);
        String instruction = "";
        if (rd) for(String clause:clauses(active)) {
            String part=flat(clause);
            if (!has(NON_REQUEST,part) && (has(REQUEST,part) || has(DELIVERY,part) && has(REVIEW_TARGET,part))) {
                instruction=part; break;
            }
        }
        boolean asks = !instruction.isEmpty() || rd && !reply && has(REVIEW_TARGET,topic)
                && !has(NON_REQUEST,flat(active+" "+topic)) && !has(APPROVED_TERM,flat(active+" "+topic));
        boolean approved = !asks && has(APPROVED_TERM,flat(active+" "+topic)) && !has(NON_REQUEST,flat(active))
                && (has(DELIVERY,active) || !reply && has(APPROVED_TERM,topic));
        Labels sets=new Labels();
        if (rd) {
            if (!instruction.isEmpty()) sets.collect(instruction,false);
            if (sets.versions.isEmpty()) sets.collect(active,false);
            if (sets.versions.isEmpty() && !reply) sets.collect(topic,false);
            for(String name:names) if(name!=null) {
                Labels typed=new Labels(); typed.collect(FILE_EXT.matcher(bounded(name)).replaceFirst(""),true);
                if (sets.versions.isEmpty()) sets.versions.putAll(typed.versions);
                else for(Map.Entry<String,Set<String>> candidate:typed.versions.entrySet()) {
                    String typedCode=candidate.getKey();
                    if (sets.versions.containsKey(typedCode)) {
                        if (sets.versions.get(typedCode).isEmpty()) sets.versions.get(typedCode).addAll(candidate.getValue());
                        continue;
                    }
                    for (String known : new ArrayList<>(sets.versions.keySet())) {
                        if (known.length()==typedCode.length() && known.replace('З','3').equals(typedCode) && !known.equals(typedCode)) {
                            Set<String> versions=sets.versions.remove(known);
                            if (versions.isEmpty()) versions.addAll(candidate.getValue());
                            sets.versions.put(typedCode,versions);
                        }
                    }
                }
            }
        }
        String eventText=(reply ? "" : topic+"\n")+active;
        boolean eventNow=!has(EVENT_PAST,eventText) && (has(EVENT_ACTIVE,eventText) || !reply && has(TIME,eventText));
        String category = asks ? REVIEW : approved ? APPROVED
                : eventNow && has(COMM,eventText) ? COMMISSION : eventNow && has(MEET,eventText) ? MEETING : INFO;
        String[] event = category.equals(COMMISSION)||category.equals(MEETING) ? event(eventText,received) : new String[]{"",""};
        String due = asks && received!=null ? BusinessDays.fifth(received) : "";
        String label = asks ? "Комплект РД на проверку" : category;
        String summary = category.equals(INFO) ? readable(scope.subject,scope.body) : label;
        if (!sets.versions.isEmpty() && (asks || approved)) summary += ". Шифр: "+sets.description();
        if (!event[0].isEmpty()) summary += " · "+event[0]+(event[1].isEmpty()?"":" "+event[1]);
        String action = asks ? "Проверить комплект РД"
                : category.equals(COMMISSION)||category.equals(MEETING) ? "Принять участие"
                : "Прочитать письмо";
        return new Result(project(scope,pdf),company(scope,flat(pdf)),scope.sender,document(scope,pdf),sets,category,summary,action,due,event);
    }
}
