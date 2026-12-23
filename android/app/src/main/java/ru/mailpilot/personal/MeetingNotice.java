package ru.mailpilot.personal;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only an explicit announcement may move or close an existing invitation. */
final class MeetingNotice {
    static final Pattern REPLY = rx("^\\s*(?:re|aw|ответ)\\s*:");
    static final Pattern FORWARD = rx("^\\s*(?:fw(?:d)?(?:\\[\\d+\\])?|пересылка|переслано)\\s*:");
    static final Pattern PREFIX = rx("^(?:(?:re|aw|fw(?:d)?(?:\\[\\d+\\])?|ответ|пересылка|переслано)\\s*:\\s*)+");
    static final Pattern EVENT = rx("\\b(?:вкс|видеоконференц[а-я]*|совещани[а-я]*|встреч[аиу]|заседани[ея]|план[её]рк[а-я]*)\\b");
    static final Pattern ACTIVE = rx("\\b(?:приглаша[а-я]*|состоится|проводим|назначено|подтвержда[а-я]*|согласован[а-я]*)\\b");
    static final Pattern PROPOSED = rx("предлага[а-я]*|предварительн[а-я]*|прошу согласовать время");
    private static final Pattern QUOTE = Pattern.compile("(?imu)^\\s*(?:>|[-_]+\\s*(?:исходное|пересылаемое|original|forwarded)|"
            + "(?:от|from|отправлено|sent)\\s*:|[^\\n]{1,130}(?:пишет|wrote)\\s*:|с уважением\\b|--\\s*$)");
    private static final Pattern HEADER = Pattern.compile("(?imu)^(?:Тема|Subject)\\s*:[^\\n]*\\n");
    private static final Pattern ACTION = rx("\\b(отмен(?:а|е|ен[аоы]?|яется|или|яю|яем)|не\\s+состоится|не\\s+будет\\s+проводиться|не\\s+будет(?=[.!]|$))\\b"
            + "|\\b(?:перенос(?:е|ится|им|ят)?|переношу|перенес(?:ен[аоы]?|ли|ем)|(?:новое|изменено) время|"
            + "(?:новая|изменена) дата|(?:время|дата)(?: проведения)? изменен[ао]|изменение (?:времени|даты))\\b");
    private static final Pattern UNCERTAIN = rx("\\?|\\b(?:если|возможно|возможн[а-я]+ (?:перенос|отмен)[а-я]*|предлага[а-я]*|"
            + "планируем|обсу(?:жд|д)[а-я]*|уточните|подтвердите|согласуйте|предварительн[а-я]*|ли|вопрос о|в случае|"
            + "не (?:(?:был[ао]?|будет) )?(?:отмен[а-я]*|перен[а-я]*|подтвержден[а-я]*|планиру[а-я]*)|в силе|по плану|"
            + "просьба|просим|прошу(?! обратить внимание)|отмените|не учитывайте|или)\\b");
    private static final Pattern OTHER = rx("\\b(?:срок[а-я]*|работ[уы]|выезд[а-я]*|поставк[а-я]*|заявк[а-я]*|участи[ея]|"
            + "командировк[а-я]*|согласовани[ея]|решени[ея]|поручени[ея]|доступ[а-я]*|пропуск[а-я]*|подписк[а-я]*)"
            + "(?: [а-я]+){0,2} (?:отмен[а-я]*|перен[а-я]*)\\b|"
            + "\\b(?:перен[а-я]*|отмен[а-я]*) (?:срок[а-я]*|работ[а-я]*|участи[ея]|выезд[а-я]*|решени[ея]|перенос[а-я]*|"
            + "отмен[а-я]*|согласовани[ея]|подписк[а-я]*|(?:инженерных )?сетей)\\b");
    private static final Pattern FOLLOWUP = rx("\\s+(?=(?:прошу|просьба|просим|повестк[а-я]*|дополнительно|также|ссылк[а-я]*|"
            + "вопрос[а-я]* к совещанию|место проведения|место и повестка|сроки?|материалы)\\b)");
    private static final Pattern TIME = rx("(?<![\\p{L}\\d./:-])([01]?\\d|2[0-3])([.:-])([0-5]\\d)(?![\\p{L}\\d:/-]|\\.\\d)");
    private static final String MONTH_NAMES = "января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|ноября|декабря";
    private static final List<String> MONTHS = Arrays.asList(MONTH_NAMES.split("\\|"));
    private static final Pattern DATE = rx("(?<![\\p{L}\\d./-])(\\d{1,2})[./ ](\\d{1,2}|" + MONTH_NAMES
            + ")(?:[./ ]\\s*(20\\d\\d|\\d\\d)(?!:))?(?![\\d/-]|\\.\\d)|\\b(сегодня|завтра|послезавтра)\\b");
    private static final Pattern TO = rx("\\b(?:на|теперь|стало|новая дата|новое время)\\b");
    private static final Pattern GENERIC = rx("\\b(?:вкс|видеоконференц[а-я]*|совещани[а-я]*|встреч[аиу]|заседани[ея]|планерк[а-я]*|"
            + "перенос[а-я]*|перенес[а-я]*|отмен[а-я]*|состоится|время|времени|дат[ауые]|нов[а-я]*|начал[оа]|"
            + "изменени[ея]|приглашени[ея]|сегодняшн[а-я]*|завтрашн[а-я]*|re|fw|fwd|aw|ответ|о|об|с|в|во|к|на|по|не|от)\\b");
    private static final Pattern URL = rx("https?://[^\\s<>]+");
    private static final Pattern TRAILING = rx("\\b(?:в|на|от)\\s*(?=$|[,;·])");

    final boolean cancel;
    final Slot old, replacement;

    private MeetingNotice(boolean cancel, Slot old, Slot replacement) {
        this.cancel = cancel;
        this.old = old;
        this.replacement = replacement;
    }

    private static Pattern rx(String value) {
        return Pattern.compile(value, Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);
    }

    static String currentBody(String subject, String body) {
        if (FORWARD.matcher(subject).find()) {
            Matcher header = HEADER.matcher(body);
            if (header.find()) body = body.substring(header.end());
        }
        Matcher quote = QUOTE.matcher(body);
        return (quote.find() ? body.substring(0, quote.start()) : body).trim();
    }

    static String link(String text) {
        Matcher m = URL.matcher(text);
        return m.find() ? m.group().replaceFirst("[.,;)]*$","") : "";
    }

    private static String plain(String value) {
        return URL.matcher(value).replaceAll(" ").toLowerCase(Locale.ROOT).replace('ё','е')
                .replace('–','-').replace('—','-').replace('_',' ').replace('\u00a0',' ')
                .replaceAll("\\s+"," ").trim();
    }

    static String cleanTitle(String title) {
        String text = TIME.matcher(DATE.matcher(title.replace('–','-').replace('—','-')).replaceAll(" ")).replaceAll(" ");
        text = TRAILING.matcher(text).replaceAll(" ").replaceAll("\\(\\s*\\)"," ").replaceAll("\\s+"," ").trim();
        return text.replaceAll("^[ ·,;:_–—-]+|[ ·,;:_–—-]+$","");
    }

    static String topic(String title) {
        return GENERIC.matcher(plain(cleanTitle(title))).replaceAll(" ").replaceAll("[^а-яa-z0-9]+"," ").trim();
    }

    static final class Slot {
        String day = "", time = "";
        boolean ambiguous;
        boolean any() { return !day.isEmpty() || !time.isEmpty(); }
        private void date(String value) {
            if (!day.isEmpty() && !day.equals(value)) ambiguous = true;
            day = value;
        }
    }

    /** Parse one slot. Ambiguous dates never apply a change to an existing meeting. */
    static Slot slot(String source, LocalDate received) {
        String text = plain(source);
        Slot slot = new Slot();
        Matcher clock = TIME.matcher(text);
        StringBuffer other = new StringBuffer();
        while (clock.find()) {
            int minute = Integer.parseInt(clock.group(3));
            if (clock.group(2).equals(".") && minute >= 1 && minute <= 12
                    && !text.substring(0,clock.start()).matches(".*\\bв\\s*$")) continue;
            String value = (clock.group(1).length()==1 ? "0" : "") + clock.group(1) + ":" + clock.group(3);
            if (!slot.time.isEmpty() && !slot.time.equals(value)) slot.ambiguous = true;
            slot.time = value;
            clock.appendReplacement(other, " ");
        }
        clock.appendTail(other);
        Matcher date = DATE.matcher(other);
        while (date.find()) {
            if (date.group(4) != null) {
                if (received == null) { slot.ambiguous = true; continue; }
                int delta = "сегодня".equals(date.group(4)) ? 0 : "завтра".equals(date.group(4)) ? 1 : 2;
                slot.date(received.plusDays(delta).toString());
                continue;
            }
            try {
                int month = Character.isDigit(date.group(2).charAt(0)) ? Integer.parseInt(date.group(2)) : MONTHS.indexOf(date.group(2))+1;
                int year;
                if (date.group(3) != null) {
                    year = Integer.parseInt(date.group(3));
                    if (year < 100) year += 2000;
                } else if (received != null) {
                    year = received.getYear() + ((received.getMonthValue() >= 11 && month <= 2) ? 1 : 0);
                } else continue;
                slot.date(LocalDate.of(year,month,Integer.parseInt(date.group(1))).toString());
            } catch (DateTimeException badDate) {
                slot.ambiguous = true;
            }
        }
        return slot;
    }

    static boolean possible(String value) {
        String text = value.toLowerCase(Locale.ROOT);
        return text.contains("отмен") || text.contains("перено") || text.contains("перенес")
                || text.contains("не состои") || text.contains("не будет")
                || (text.contains("врем") || text.contains("дат")) && (text.contains("измен") || text.contains("нов"));
    }

    static MeetingNotice parse(String subject, String body, LocalDate received) {
        if (!possible(subject) && !possible(body)) return null;
        String text = plain(body);
        boolean reply = REPLY.matcher(subject).find();
        if (!ACTION.matcher(text).find() && !reply) text = plain(subject + " " + body);
        Matcher action = ACTION.matcher(text);
        if (!action.find()) return null;
        int start = action.start(), end = action.end();
        boolean canceled = action.group(1) != null;
        if (canceled && action.find()) {
            if (action.group(1) == null && text.substring(end,action.start()).matches("[, .!;:-]+(?:(?:и|а) )?")) {
                start = action.start(); end = action.end(); canceled = false;
            } else if (action.group(1) == null) return null;
        }
        String before = text.substring(0,start);
        String[] parts = before.split("(?<=[.!?])\\s+",-1);
        String lead = parts[parts.length-1];
        String after = FOLLOWUP.split(text.substring(end),2)[0];
        String sentence = lead + text.substring(start,end) + after;
        if (UNCERTAIN.matcher(sentence).find() || OTHER.matcher(sentence).find()) return null;
        if (!EVENT.matcher(sentence).find()) {
            String prefix = lead.replaceAll("\\b(?:внимание|коллеги|добрый день|сообщаю|сообщаем|подтверждаю|уважаемые коллеги|что|о|об|сегодня|завтра|на|в)\\b","");
            if (prefix.matches(".*[a-zа-я].*") || !after.trim().isEmpty()
                    && !after.trim().matches("(?:[.!,:;-]+|(?:\\d|на\\b|в\\b|с\\b|сегодня\\b|завтра\\b|послезавтра\\b).*)"))
                return null;
        }
        if (canceled) {
            Slot old = slot(sentence,received);
            return old.ambiguous || sentence.contains("без изменений") ? null : new MeetingNotice(true,old,new Slot());
        }
        String oldText = lead, newText = after;
        int instead = after.indexOf(" вместо ");
        if (instead >= 0) {
            oldText += " " + after.substring(instead + 8);
            newText = after.substring(0,instead);
        } else {
            Matcher to = TO.matcher(after);
            while (to.find()) {
                String prefix = after.substring(0,to.start());
                if (slot(prefix,received).any()) {
                    oldText += " " + prefix;
                    newText = after.substring(to.end());
                    break;
                }
            }
        }
        Slot old = slot(oldText,received), next = slot(newText,received);
        return old.ambiguous || next.ambiguous || !next.any() ? null : new MeetingNotice(false,old,next);
    }
}
