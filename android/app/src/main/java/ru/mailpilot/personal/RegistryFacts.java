package ru.mailpilot.personal;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.time.DateTimeException;
import java.time.LocalDate;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Only extracted facts survive. No attachment contents or PDF pages enter the register. */
final class RegistryFacts {
    private RegistryFacts() {}
    static final int MAX_CODES=24;
    private static final Pattern SPACE=Pattern.compile("[\\s\\u00a0]+");
    private static final Pattern DASH=Pattern.compile("[‐‑‒–—−]");
    private static final Pattern TRIM_CODE=Pattern.compile("\\s*([./-])\\s*");
    private static final Pattern BAD=rx("^(?:ПРИЛ(?:ОЖЕНИЕ)?|ЛИСТ|ТОМ|КНИГА|РЕВ(?:ИЗИЯ)?|РЕД|ГОСТ|СНИП|СП|ВХ|ИСХ|ПИСЬМО|СКАН|SCAN|ANNEX|APPENDIX|КОПИЯ|РД|ФЗ|ПРОЕКТ|IMAGE|IMG|НА|ОТ|ДО|ИМЯ|REV)(?=[0-9./-]|$)");
    private static final String BODY="[А-ЯЁA-Z]{2,10}[0-9А-ЯЁA-Z]{0,6}(?:[./-][А-ЯЁA-Z0-9]{1,12}){0,6}";
    private static final Pattern SUFFIX=rx("^"+BODY+"$");
    private static final String NUMERIC_PREFIX="\\d{4,12}-(?:\\d{1,12}-)?";
    private static final Pattern FULL=rx("^"+NUMERIC_PREFIX+"("+BODY+")$");
    private static final Pattern CODE=rx("(?<![А-ЯA-ZЁ0-9/.-])("+NUMERIC_PREFIX+")?("+BODY+")(?![А-ЯA-ZЁ0-9/-]|\\.[\\p{L}\\d])");
    private static final Pattern SECTION_LABEL=rx("(?:\\b(?:шифр(?:ом|а)?|код|рд|комплект(?:а|ом)?|замечания к|раздел)\\s*[:№«\"(]*|\\(\\s*)$");
    private static final Pattern OLD=rx("(?:ранее направля|(?:ответ\\p{L}*|таблиц\\p{L}* ответов) на замечани\\p{L}*|устранени[яю] замечани\\p{L}*)[^;]{0,105}$");
    private static final Pattern PREVIOUS_PART=rx("(?:исх\\.?|вх\\.?|договор\\p{L}*|письм\\p{L}*)\\s*[.№:#]*\\s*$");
    private static final Pattern EXT=rx("\\.(?:pdf|docx?|xlsx?|dwg|rtf|txt|rar|zip|7z|odt|eml|jpe?g|png)$");
    private static final Pattern AFTER_TITLE=rx("^[ ,:]*[«\"]([^;\\n]{4,250}?)[»\"][., ]*(?=(?:рев|ред|rev))");
    private static final Pattern REV=rx("^[\\s·:,;(._«\"\\[)-]{0,16}(?:ревиз(?:ия|ии|ию)?|редакци[яию]|рев|ред|rev(?:ision)?|Pes)[\\s.:№#_-]{0,10}(\\d{1,4}(?:\\.\\d{1,4}){0,2}[а-яёa-z]?)(?![\\p{L}\\d]|\\.\\d)");
    private static final Pattern FWD=rx("^(?:(?:re|aw|fw(?:d)?(?:\\[\\d+\\])?|ответ|переслано|пересылка)\\s*:\\s*)+");
    private static final Pattern IS_REPLY=rx("^(?:re|aw|ответ)\\s*:");
    private static final Pattern FROM=rx("^(?:от|от кого|from|отправитель)\\s*:\\s*(.+)");
    private static final Pattern COMPANY=rx("^(?:письмо\\s+)?(?:от\\s+)?(ООО|АО|ПАО|ЗАО|ОАО|ГУП|МУП|ФГУП)\\s*[«\"“]([^»\"”]{2,90})[»\"”]");
    private static final Pattern FORWARD_MARK=rx("^(?:[-_ ]*(?:пересылаемое|пересланное|исходное|forwarded|original) (?:письмо|сообщение|message)|on .+wrote:|.{1,140}\\d:\\d{2}.{0,140}пишет:)");
    private static final Pattern NEW=rx("нов(?:ая|ой|ую) ревизи[ияю]|на повторн\\p{L}* (?:проверк\\p{L}*|согласовани\\p{L}*)|направля(?:ю|ем) [^.;]{0,95}(?:откорректированн|исправленн|доработанн|повторно)");
    private static final Pattern REVIEW=rx("на (?:повторн\\p{L}* )?(?:проверк[уе]|рассмотрение|согласование|утверждение)|просим (?:вас )?(?:рассмотреть|согласовать|проверить)");
    private static final Pattern RESULT=rx("(?:результат\\p{L}* рассмотрени|замечани[яй] (?:к|по)|по результатам проверк|о рассмотрении (?:рд|рабочей документации))");
    private static final Pattern APPROVAL=rx("утвержд[её]нн\\p{L}* (?:комплект\\p{L}* )?(?:рд|рабоч\\p{L}* документац)|(?:рд|рабочая документация) утверждена");
    private static final Pattern RD=rx("(?<!\\p{L})рд(?!\\p{L})|рабоч\\p{L}* документаци");
    private static final Pattern GREETING=rx("^(?:добры[йе] (?:день|вечер|утро)|здравствуйте|коллеги)[!.,: ]+");
    private static final Pattern GENERIC=rx("^(?:добры[йе] (?:день|вечер|утро)|здравствуй|с уважением|"
            +"(?:(?:прошу|просим|просьба) (?:вас )?)?направить в работу|отправлено (?:из|с) |sent from|https?://|"
            +"(?:тел\\.|моб\\.|e-?mail)\\s*[:.]|тема:|от кого:|(?:коллеги|для сведения|для информации)[!, .]*$)");
    private static final Pattern HEADER_ONLY=rx("^(?:(?:письмо )?от .{1,100} )?(?:исх\\.?|№|исходящее письмо)\\s*[:№ #]*[\\p{L}\\d./-]+(?: от [\\d./_ -]+г?\\.?)?$");
    private static final Pattern NAME_ONLY=Pattern.compile("^(?:[А-ЯЁ][а-яё]{1,30} ){1,2}[А-ЯЁ][а-яё]{1,30}[!,.]?$");
    private static final Pattern ANSWER=rx("ответ\\p{L}* на замечани|устранени[ея] замечани|снят[ьи]\\p{L}* замечани");
    private static final Pattern COMMENTS=rx("комментари[ийе]|замечани[яйе]");
    private static final Pattern OWNER=rx("согласовани[ея] с собственник");
    private static final Pattern SUBJECT_RD=rx("переустройств\\p{L}* (?:сетей |сети )?(наружного освещения|водоснабжения|газоснабжения|водоотведения|связи|электроснабжения|теплоснабжения)");
    private static final Pattern DOC=rx("(?:\\bисх(?:одящее письмо)?[ .:#№]{0,6}|№\\s*|^\\s*(?=\\d{2,} |\\d+/\\d+))([А-ЯЁA-Z0-9]{1,24}(?:[./-][А-ЯЁA-Z0-9]{1,16}){0,6})(?![\\p{L}\\d/-])");
    private static final Pattern REFERENCE=rx("(?:\\bна (?:ваш(?:е|его)? )?(?:письмо )?(?:исх\\.?)?\\s*$|\\b(?:ответ на|письм[оаеу]|письмом|письма[хми]*|обращени[ея]|по замечаниям|в дополнение к)\\b[^;]{0,115}$)");
    private static final Pattern NOT_DOC=rx("(?:договор\\p{L}*|контракт\\p{L}*|ревиз\\p{L}*|ред|рев|приложени\\p{L}*|книг[аи]|том|лист|пункт)[ .:]*$");
    private static final String DATE="(?:[«\"(]?)(\\d{1,2})[»\") ._/]+(\\d{1,2}|[а-яё]{3,10})[ ./_]+(20\\d{2}|\\d{2})(?!\\d)";
    private static final Pattern DATE_AFTER=rx("^\\s*[,;]?\\s*от\\s*"+DATE);
    private static final Pattern DATE_BEFORE=rx("\\bот\\s+"+DATE+"\\s*(?:г(?:ода)?\\.?)?\\s*(?:исх\\.?)?$");
    private static final List<String> MONTHS=Arrays.asList("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря");

    private static Pattern rx(String value) {
        return Pattern.compile(value,Pattern.CASE_INSENSITIVE|Pattern.UNICODE_CASE);
    }
    static String flat(String value) {
        return SPACE.matcher(value.replace('\u00ad',' ')).replaceAll(" ").trim();
    }
    static String fold(String value) {
        return DASH.matcher(value.toUpperCase(Locale.ROOT)).replaceAll("-");
    }
    static String key(String value) {
        return TRIM_CODE.matcher(fold(value.trim())).replaceAll("$1");
    }
    static String numberKey(String value) {
        return TRIM_CODE.matcher(fold(value.trim().replace("№",""))).replaceAll("$1");
    }
    private static boolean digit(String value) {
        for(int i=0;i<value.length();i++) if(Character.isDigit(value.charAt(i))) return true;
        return false;
    }
    private static String day(Matcher date) {
        if(!date.find()) return "";
        try {
            String m=date.group(2).toLowerCase(Locale.ROOT);
            int month=digit(m)?Integer.parseInt(m):MONTHS.indexOf(m)+1;
            int year=Integer.parseInt(date.group(3));
            return LocalDate.of(year<100?year+2000:year,month,Integer.parseInt(date.group(1))).toString();
        } catch(DateTimeException|NumberFormatException ignored) {return "";}
    }

    private static final class Scope {
        final String topic;
        String original="";
        String body;
        Scope(JSONObject message) {
            String title=message.optString("subject").trim();
            boolean reply=IS_REPLY.matcher(title).find();
            topic=FWD.matcher(title).replaceFirst("");
            StringBuilder output=new StringBuilder();
            String[] lines=message.optString("body").replace('\r','\n').split("\n");
            for (int i=0;i<lines.length && output.length()<16000;i++) {
                String line=lines[i].trim();
                if (line.startsWith(">")) continue;
                if (FORWARD_MARK.matcher(line).find()) {
                    if (reply) break;
                    continue;
                }
                Matcher from=FROM.matcher(line);
                if (from.find()) {
                    if (reply) break;
                    String sender=from.group(1);
                    if (sender.contains("@") || COMPANY.matcher(sender).find()) {
                        original=sender;
                        output.setLength(0);
                        continue;
                    }
                }
                output.append(line).append(' ');
            }
            body=flat(output.toString());
        }
    }

    private static final class Evidence {
        final Map<String,Set<String>> codes=new LinkedHashMap<>();
        final Set<String> old=new LinkedHashSet<>();
        final Map<String,String> candidates=new LinkedHashMap<>();
        final Map<String,String> references=new LinkedHashMap<>();
        void label(String raw,String revision) {
            String code=key(raw);
            Matcher full=FULL.matcher(code);
            String section=full.matches()?full.group(1):code;
            if(BAD.matcher(section).find() || !SUFFIX.matcher(section).matches() || !digit(code))return;
            if (!codes.containsKey(code) && codes.size()>=MAX_CODES) return;
            Set<String> values=codes.get(code);
            if (values==null) {values=new LinkedHashSet<>();codes.put(code,values);}
            if(!revision.isEmpty()) values.add(revision.toUpperCase(Locale.ROOT));
        }
        void scan(String source, boolean file) {
            if(source.isEmpty())return;
            String text=DASH.matcher(flat(source)).replaceAll("-");
            if(file) text=EXT.matcher(text).replaceFirst("").replace('_',' ');
            Matcher match=CODE.matcher(text);
            while(match.find() && codes.size()<MAX_CODES) {
                boolean full=match.group(1)!=null;
                String suffix=match.group(2);
                if((!full && !digit(suffix)) || BAD.matcher(suffix).find())continue;
                String before=text.substring(Math.max(0,match.start()-120),match.start());
                if (PREVIOUS_PART.matcher(before).find()) continue;
                String tail=text.substring(match.end(),Math.min(text.length(),match.end()+(full?330:64)));
                if(full) {
                    Matcher title=AFTER_TITLE.matcher(tail);
                    if(title.find() && !CODE.matcher(title.group(1)).find())tail=tail.substring(title.end());
                }
                Matcher rev=REV.matcher(tail);
                String version=rev.find()?rev.group(1):"";
                if(!full && version.isEmpty() && !SECTION_LABEL.matcher(before).find()
                        && !(file && suffix.equals(suffix.toUpperCase(Locale.ROOT))))continue;
                String code=match.group();
                if(OLD.matcher(before).find()) {
                    old.add(key(code));
                    continue;
                }
                label(code,version);
            }
        }
        void documents(String source,boolean subject) {
            String text=DASH.matcher(flat(source)).replaceAll("-");
            Matcher m=DOC.matcher(text);
            while(m.find() && references.size()<40) {
                String number=m.group(1);
                if(!digit(number) || number.length()>48) continue;
                String left=text.substring(Math.max(0,m.start()-120),m.start());
                if (NOT_DOC.matcher(left).find())continue;
                String tail=text.substring(m.end(),Math.min(m.end()+64,text.length()));
                String date=day(DATE_AFTER.matcher(tail));
                if(date.isEmpty() && DATE_AFTER.matcher(tail).find())continue;
                if(date.isEmpty())date=day(DATE_BEFORE.matcher(left));
                int end=Math.max(left.lastIndexOf(". "),left.lastIndexOf("; "));
                if(end>=0 && !left.endsWith("исх. "))left=left.substring(end+2);
                boolean ref=REFERENCE.matcher(left).find();
                if (subject && left.toLowerCase(Locale.ROOT).startsWith("письмо от"))ref=false;
                if(ref) {
                    if(!date.isEmpty() || !references.containsKey(number))references.put(number,date);
                } else if(m.group().toLowerCase(Locale.ROOT).startsWith("исх") || m.start()==0 && !date.isEmpty()) {
                    if(!date.isEmpty() || !candidates.containsKey(number))candidates.put(number,date);
                }
            }
        }
    }

    static String caption(String text) {
        String title=GREETING.matcher(FWD.matcher(flat(text)).replaceFirst("")).replaceFirst("");
        if (title.length()<4 || GENERIC.matcher(title).find() || HEADER_ONLY.matcher(title).matches()
                || NAME_ONLY.matcher(title).matches()) return "";
        return title.length()>210? title.substring(0,207)+"…":title;
    }
    static String party(String address) {
        String text=flat(address);
        int start=text.indexOf('<');
        if (start>0) text=text.substring(0,start);
        else if(start==0 && text.indexOf('>')>0)text=text.substring(1,text.indexOf('>'));
        return text.replaceAll("^\"|\"$","").trim();
    }
    static JSONObject facts(JSONObject msg,String cover) throws JSONException {
        Scope scope=new Scope(msg);
        String pdf=cover==null?"":flat(cover.substring(0,Math.min(cover.length(),240000)));
        Evidence e=new Evidence();
        e.scan(scope.topic,false);
        e.scan(scope.body,false);
        e.scan(pdf,false);
        JSONArray parts=msg.optJSONArray("parts");
        boolean commentsFile=false;
        if(parts!=null)for(int i=0;i<Math.min(parts.length(),80);i++){
            JSONObject part=parts.optJSONObject(i);
            if(part==null) continue;
            String name=part.optString("name");
            if(COMMENTS.matcher(name).find())commentsFile=true;
            e.scan(name,true);
        }
        String sourceCodes=msg.optString("code");
        if(!sourceCodes.isEmpty()) {
            for(String code:sourceCodes.split(",")) {
                if(e.old.contains(key(code))) continue;
                e.label(code,sourceCodes.contains(",")?"":msg.optString("revision"));
            }
        }
        JSONArray codes=new JSONArray();
        for(Map.Entry<String,Set<String>> pair:e.codes.entrySet()) {
            String rev=pair.getValue().size()==1?pair.getValue().iterator().next():"";
            codes.put(new JSONObject().put("code",pair.getKey()).put("revision",rev));
        }
        boolean reply=IS_REPLY.matcher(msg.optString("subject")).find();
        if(!reply)e.documents(scope.topic,true);
        e.documents(pdf,false);
        e.documents(scope.body,false);
        String number=msg.optString("originalNumber"), date=msg.optString("originalDate");
        if (number.isEmpty() && e.candidates.size()==1) number=e.candidates.keySet().iterator().next();
        String own=e.candidates.get(number);
        if(own!=null && !own.isEmpty())date=own;
        JSONArray refs=new JSONArray();
        for(Map.Entry<String,String> ref:e.references.entrySet()) {
            if(!numberKey(ref.getKey()).equals(numberKey(number)))
                refs.put(new JSONObject().put("number",ref.getKey()).put("date",ref.getValue()));
        }
        String author=msg.optString("contractor");
        Matcher company=COMPANY.matcher(scope.topic);
        if(author.isEmpty() && company.find())author=company.group(1).toUpperCase(Locale.ROOT)+" «"+company.group(2)+"»";
        if(author.isEmpty()) author=party(msg.optString("originalSender"));
        if(author.isEmpty()) author=party(scope.original.isEmpty()?msg.optString("from"):scope.original);

        String source=scope.topic+" "+scope.body+" "+pdf;
        String current=scope.topic+" "+scope.body;
        String category=msg.optString("category");
        boolean tiedToRd=codes.length()>0 || RD.matcher(source).find();
        boolean submit=msg.optBoolean("review") || NEW.matcher(source).find();
        String stage="";
        if("Проверка РД".equals(category) || msg.optBoolean("review"))stage="РД на проверку";
        else if("Утверждённая РД".equals(category))stage="РД утверждена";
        else if("Комиссия".equals(category)||"Совещание".equals(category))stage=category;
        else if(tiedToRd) {
            if(APPROVAL.matcher(source).find()) stage="РД утверждена";
            else if(OWNER.matcher(current).find())stage="Согласование с собственником";
            else if(!submit && ANSWER.matcher(current).find())stage="Ответы на замечания";
            else if(reply && (commentsFile || COMMENTS.matcher(scope.body).find()))stage="Замечания по РД";
            else if(reply) stage="Ответ по РД";
            else if(RESULT.matcher(source).find() && !submit)stage="Результаты рассмотрения РД";
            else if(submit || REVIEW.matcher(source).find())stage="РД на проверку";
            else if(commentsFile || COMMENTS.matcher(current).find())stage="Замечания по РД";
            else stage="Рабочая документация";
        }
        String discipline="";
        Matcher indication=SUBJECT_RD.matcher(source);
        if(tiedToRd && indication.find()) {
            discipline="Переустройство сетей "+indication.group(1).toLowerCase(Locale.ROOT);
            if(indication.find())discipline="";
        }
        return new JSONObject().put("pdf",!pdf.isEmpty()).put("codes",codes)
            .put("number",number).put("date",date).put("author",author).put("refs",refs)
            .put("stage",stage).put("discipline",discipline).put("submission",submit || stage.equals("РД на проверку"));
    }
}
