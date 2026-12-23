package ru.mailpilot.personal;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.OutputStream;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static ru.mailpilot.personal.RegistryFacts.*;

/** Immutable register projection. Never changes the original mail, flags or tasks. */
public final class RegistryData {
    private static final String STORE="_registry";
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("dd.MM.yyyy",java.util.Locale.ROOT);
    private static final DateTimeFormatter TIME=DateTimeFormatter.ofPattern("HH:mm",java.util.Locale.ROOT);
    private static final Pattern MID=Pattern.compile("<[^<>\\s]+>");
    private static final Pattern TERM=Pattern.compile("[\\s,;]+");
    /** Called at ingestion, while the cover can still be inspected in memory. */
    public static void annotate(JSONObject j,String coverText) throws JSONException {
        JSONObject facts=RegistryFacts.facts(j,coverText);
        String text=j.optString("body");
        // Keep only an index of terms from the cover and the portion outside
        // the cached list preview. Never persist the PDF text or PDF bytes.
        if(coverText!=null && !coverText.isEmpty() || text.length()>360) {
            String tail=text.length()>360?text.substring(330,Math.min(text.length(),12000)):"";
            String tokens=wordIndex((coverText==null?"":coverText)+" "+tail);
            if(!tokens.isEmpty())facts.put("words",tokens);
        }
        j.put(STORE,facts);
    }

    private static final Pattern WORD=Pattern.compile("[\\p{L}\\p{Nd}]{2,64}");
    private static String wordIndex(String text) {
        Matcher words=WORD.matcher(fold(text.substring(0,Math.min(text.length(),48000))).replace('Ё','Е'));
        Set<String> unique=new LinkedHashSet<>();
        while(words.find() && unique.size()<512)unique.add(words.group());
        if(unique.isEmpty())return "";
        StringBuilder out=new StringBuilder(".");
        java.security.MessageDigest sha=digest();
        for(String word:unique)out.append(termId(sha,word)).append('.');
        return out.toString();
    }
    private static java.security.MessageDigest digest(){
        try{return java.security.MessageDigest.getInstance("SHA-256");}
        catch(java.security.NoSuchAlgorithmException e){throw new IllegalStateException(e);}
    }
    private static String termId(java.security.MessageDigest sha,String word){
        byte[] bytes=sha.digest(word.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        return java.util.Base64.getEncoder().withoutPadding().encodeToString(java.util.Arrays.copyOf(bytes,8));
    }
    // Normalize once per keystroke, not once for every row in the mailbox.
    static final class Search {
        final String[] terms,aliases,ids;
        Search(String input){
            terms=TERM.split(fold(input==null?"":input.trim()).replace('Ё','Е'));
            aliases=new String[terms.length];ids=new String[terms.length];
            java.security.MessageDigest sha=digest();
            for(int i=0;i<terms.length;i++){
                String word=terms[i];
                aliases[i]=key(word);
                if(WORD.matcher(word).matches())ids[i]="."+termId(sha,word)+".";
            }
        }
    }

    private static JSONObject facts(JSONObject msg) {
        JSONObject data=msg.optJSONObject(STORE);
        if(data!=null) return data;
        // The pre-register version stored the preview and attachments, but not the facts.
        try { return RegistryFacts.facts(msg,""); }
        catch(JSONException e) {return new JSONObject();}
    }

    private static String projectKey(String name) {
        return MailRules.NO_PROJECT.equals(name) ? "" : name.trim().toLowerCase(java.util.Locale.ROOT);
    }

    private static boolean qualified(String code) {
        int parts=1,digits=0,letters=0;
        for (int i=0;i<code.length();i++) {
            char c=code.charAt(i);
            if(c=='-'||c=='/'||c=='.')parts++;
            else if(Character.isDigit(c))digits++;
            else if(Character.isLetter(c))letters++;
        }
        return digits>0 && letters>0 && (parts>=3 && digits+letters>=6 || parts==2 && digits>=4 && letters>=2);
    }

    /** One row per message. Distinct forwardings are separate, even when the document is identical. */
    public static final class Row {
        public final String id,date,time,direction,party,number,docDate,project,code,revision,topic,stage;
        public final String reason,searchable;
        public final long timestamp;
        public final boolean outgoing;
        public final JSONObject letter;
        public final List<String> codes;
        private final String words;
        private final Map<String,String> versions=new LinkedHashMap<>();
        private Row(Entry e,String sentFolder) {
            letter=e.msg;
            id=letter.optString("id");
            timestamp=letter.optLong("timestamp");
            ZonedDateTime stamp=Instant.ofEpochMilli(timestamp).atZone(MSK);
            date=timestamp<=0?"":DATE.format(stamp);
            time=timestamp<=0?"":TIME.format(stamp);
            outgoing=letter.optBoolean("outgoing") || (sentFolder!=null&&!sentFolder.isEmpty()
                    && sentFolder.equalsIgnoreCase(letter.optString("folder")));
            direction=outgoing?"Исходящее":"Входящее";
            String author=e.facts.optString("author",letter.optString("from"));
            party=outgoing&&!letter.optString("to").isEmpty()?RegistryFacts.party(letter.optString("to")):author;
            number=e.number;
            docDate=humanDate(e.iso);
            project=letter.optString("project",MailRules.NO_PROJECT);
            reason=e.reason;
            for(String label:e.codes)versions.put(label,e.revisions.getOrDefault(label,""));
            codes=Collections.unmodifiableList(new ArrayList<>(versions.keySet()));
            code=codes.isEmpty()?"":codes.get(0);
            revision=revision(code);
            String kind=e.facts.optString("stage");
            if(kind.isEmpty() && !codes.isEmpty())kind=reason.isEmpty()?"Рабочая документация":"Ответ по РД";
            stage=kind;
            String title=caption(letter.optString("subject"));
            if(title.isEmpty())title=caption(letter.optString("summary"));
            String discipline=e.facts.optString("discipline");
            if(!stage.isEmpty() && !codes.isEmpty())topic=stage+(discipline.isEmpty()?"":" · "+discipline);
            else if(!title.isEmpty())topic=title;
            else if(!stage.isEmpty())topic=stage;
            else if(!number.isEmpty())topic="Письмо № "+number;
            else topic=letter.optJSONArray("parts")!=null&&letter.optJSONArray("parts").length()>0?"Письмо с вложением":"Без темы";
            StringBuilder terms=new StringBuilder();
            for(String s:new String[]{date,time,direction,party,author,number,docDate,project,topic,stage,
                    letter.optString("from"),letter.optString("to"),letter.optString("subject"),
                    letter.optString("summary"),letter.optString("body"),letter.optString("contractor")}) {
                terms.append(s,0,Math.min(s.length(),700)).append(' ');
            }
            for(String c:codes)terms.append(c).append(" ревизия ").append(revision(c)).append(' ');
            JSONArray refs=e.facts.optJSONArray("refs");
            if(refs!=null)for(int i=0;i<refs.length();i++) {
                JSONObject ref=refs.optJSONObject(i);
                if(ref!=null)terms.append(ref.optString("number")).append(' ').append(humanDate(ref.optString("date"))).append(' ');
            }
            JSONArray files=letter.optJSONArray("parts");
            if(files!=null)for(int i=0;i<Math.min(files.length(),40);i++) {
                JSONObject file=files.optJSONObject(i);
                if(file!=null)terms.append(file.optString("name")).append(' ');
            }
            searchable=fold(terms.toString()).replace('Ё','Е');
            words=e.facts.optString("words");
        }
        private static String humanDate(String value) {
            if(value==null||value.isEmpty())return "";
            try { return DATE.format(LocalDate.parse(value)); }
            catch(java.time.DateTimeException ignored) {return value;}
        }
        public String revision(String label) {
            if(label==null || label.isEmpty())return "";
            return versions.getOrDefault(key(label),"");
        }
        public boolean matches(String query) {
            if(query==null || query.trim().isEmpty())return true;
            return contains(new Search(query));
        }
        boolean contains(Search query) {
            for(int i=0;i<query.terms.length;i++){
                String term=query.terms[i];
                if(term.isEmpty() || term.equals("№"))continue;
                String alias=query.aliases[i];
                if(versions.containsKey(alias))continue;
                if(searchable.contains(term))continue;
                if(query.ids[i]!=null && words.contains(query.ids[i]))continue;
                if(term.length()==1 && Character.isLetter(term.charAt(0)) && query.terms.length>1)continue;
                if(term.startsWith("№") && searchable.contains(term.substring(1)))continue;
                return false;
            }
            return true;
        }
    }

    private static final class Entry {
        final JSONObject msg,facts;
        final String number,iso,project;
        String reason="";
        boolean ambiguous;
        final Set<String> codes=new LinkedHashSet<>();
        final Map<String,String> revisions=new HashMap<>();
        final Set<Entry> parents=new LinkedHashSet<>(), links=new LinkedHashSet<>();
        Entry(JSONObject msg) {
            this.msg=msg;
            facts=facts(msg);
            number=facts.optString("number",msg.optString("originalNumber"));
            iso=facts.optString("date",msg.optString("originalDate"));
            project=projectKey(msg.optString("project"));
            JSONArray tags=facts.optJSONArray("codes");
            if(tags!=null)for(int i=0;i<tags.length();i++) {
                JSONObject tag=tags.optJSONObject(i);
                if(tag==null)continue;
                String code=key(tag.optString("code")),rev=tag.optString("revision");
                if(code.isEmpty()) continue;
                codes.add(code);
                if(!rev.isEmpty()) {
                    String prior=revisions.get(code);
                    revisions.put(code,prior==null||prior.equals(rev)?rev:"");
                }
            }
        }
        void link(Entry other) {
            if(other==this)return;
            if(MailRules.MIXED.equals(msg.optString("project")) || MailRules.MIXED.equals(other.msg.optString("project"))
                    || !project.isEmpty() && !other.project.isEmpty() && !project.equals(other.project))return;
            parents.add(other);
            links.add(other);
            other.links.add(this);
        }
        void connect(Map<String,List<Entry>> byNumber,Map<String,List<Entry>> byMessage) {
            JSONArray refs=facts.optJSONArray("refs");
            if(refs!=null)for(int i=0;i<refs.length();i++) {
                JSONObject ref=refs.optJSONObject(i);
                if(ref==null)continue;
                String stamp=ref.optString("date");
                List<Entry> options=byNumber.get(numberKey(ref.optString("number")));
                if(options==null)continue;
                Entry single=null;
                for(Entry other:options) {
                    if(other==this||!stamp.isEmpty()&&!stamp.equals(other.iso)) continue;
                    if(single!=null) { ambiguous=true;single=null;break; }
                    single=other;
                }
                if(single!=null && !stamp.isEmpty())link(single);
            }
            String direct=msg.optString("inReplyTo");
            Matcher ids=MID.matcher(direct.isEmpty()?msg.optString("references"):direct);
            List<Entry> candidates=null;
            while(ids.find()) {
                List<Entry> results=byMessage.get(ids.group());
                if(results!=null)candidates=results;
            }
            if(candidates!=null) {
                if(candidates.size()==1)link(candidates.get(0));
                else ambiguous=true;
            }
        }
    }

    private final Map<String,Row> byId=new HashMap<>();
    private final Map<String,List<Row>> groups=new HashMap<>();
    private final Map<String,Set<String>> linkedIds=new HashMap<>();
    public final List<Row> rows;

    public static RegistryData build(JSONArray letters,String sentFolder) {
        return new RegistryData(letters,sentFolder);
    }
    private RegistryData(JSONArray letters,String sentFolder) {
        Map<String,List<Entry>> numbers=new HashMap<>(), headers=new HashMap<>();
        List<Entry> entries=new ArrayList<>();
        Set<String> seen=new HashSet<>();
        if(letters!=null)for(int i=0;i<letters.length();i++) {
            JSONObject msg=letters.optJSONObject(i);
            if(msg==null || msg.optString("id").isEmpty() || !seen.add(msg.optString("id")))continue;
            Entry e=new Entry(msg);
            entries.add(e);
            if(!e.number.isEmpty())numbers.computeIfAbsent(numberKey(e.number),k->new ArrayList<>()).add(e);
            if(!msg.optString("messageId").isEmpty())headers.computeIfAbsent(msg.optString("messageId").trim(),k->new ArrayList<>()).add(e);
        }
        for(Entry e:entries)e.connect(numbers,headers);
        assignReplies(entries);
        List<Row> complete=new ArrayList<>();
        for(Entry e:entries) {
            Row row=new Row(e,sentFolder);
            complete.add(row);
            byId.put(row.id,row);
            for(Entry peer:e.links)
                linkedIds.computeIfAbsent(row.id,k->new HashSet<>()).add(peer.msg.optString("id"));
            for(String c:row.codes)
                groups.computeIfAbsent(c,k->new ArrayList<>()).add(row);
        }
        complete.sort((a,b)->Long.compare(b.timestamp,a.timestamp));
        rows=Collections.unmodifiableList(complete);
        for(List<Row> group:groups.values())group.sort((a,b)->Long.compare(a.timestamp,b.timestamp));
    }

    /** Reply-only components must point to a unique package; dates never flow backwards. */
    private static void assignReplies(List<Entry> all) {
        Set<Entry> visited=new HashSet<>();
        for(Entry root:all) {
            if(!root.codes.isEmpty() || root.links.isEmpty() || !visited.add(root))continue;
            ArrayDeque<Entry> queue=new ArrayDeque<>();
            queue.add(root);
            List<Entry> component=new ArrayList<>();
            Set<String> options=new LinkedHashSet<>(), projects=new HashSet<>();
            while(!queue.isEmpty()) {
                Entry e=queue.remove();
                component.add(e);
                if(!e.project.isEmpty())projects.add(e.project);
                for(Entry peer:e.links) {
                    if(!peer.project.isEmpty())projects.add(peer.project);
                    if(!peer.codes.isEmpty())options.addAll(peer.codes);
                    else if(visited.add(peer))queue.add(peer);
                }
            }
            if(options.size()!=1 || projects.size()>1)continue;
            String code=options.iterator().next();
            boolean eligible=true;
            for(Entry e:component)if(e.ambiguous){eligible=false;break;}
            if(!eligible)continue;
            for(Entry e:component) {
                e.codes.add(code);
                e.reason="Ссылка на исходное письмо";
            }
        }
        ArrayDeque<Entry> known=new ArrayDeque<>();
        for(Entry e:all)if(e.codes.size()==1 && e.revisions.size()>0)known.add(e);
        while(!known.isEmpty()) {
            Entry parent=known.remove();
            String code=parent.codes.iterator().next();
            String rev=parent.revisions.get(code);
            if(rev==null || rev.isEmpty() || parent.ambiguous)continue;
            for(Entry child:parent.links) {
                if(child.parents.size()!=1 || !child.parents.contains(parent) || !child.codes.equals(parent.codes)
                        || !child.revisions.isEmpty() || child.facts.optBoolean("submission") || child.ambiguous)continue;
                JSONArray refs=child.facts.optJSONArray("refs");
                if(refs!=null&&refs.length()>1)continue;
                child.revisions.put(code,rev);
                child.reason="Ревизия по ссылке на исходное письмо";
                known.add(child);
            }
        }
    }

    public Row find(String id) {return byId.get(id);}
    public List<Row> history(Row anchor,String code) {
        if(anchor==null||code==null)return Collections.emptyList();
        String normalized=key(code);
        if(!anchor.codes.contains(normalized))return Collections.emptyList();
        List<Row> candidates=groups.get(normalized);
        if(candidates==null || MailRules.MIXED.equals(anchor.project))return Collections.singletonList(anchor);
        String project=projectKey(anchor.project);
        Set<String> projects=new HashSet<>();
        for(Row row:candidates) {
            String name=projectKey(row.project);
            if(!name.isEmpty() && !MailRules.MIXED.equals(row.project))projects.add(name);
        }
        // A common section code is not an identity. Use explicit reply links for short codes.
        Set<String> included=new HashSet<>(), eligible=new HashSet<>();
        included.add(anchor.id);
        boolean full=qualified(normalized);
        if(full && project.isEmpty() && projects.size()==1)project=projects.iterator().next();
        for(Row row:candidates) {
            String name=projectKey(row.project);
            if(MailRules.MIXED.equals(row.project) || !name.isEmpty() && !name.equals(project))continue;
            eligible.add(row.id);
            if(full && (projects.size()<=1 || !name.isEmpty()))included.add(row.id);
        }
        ArrayDeque<String> pending=new ArrayDeque<>(included);
        while(!pending.isEmpty()) {
            for(String id:linkedIds.getOrDefault(pending.remove(),Collections.emptySet()))
                if(eligible.contains(id) && included.add(id))pending.add(id);
        }
        List<Row> result=new ArrayList<>();
        for(Row row:candidates)if(included.contains(row.id))result.add(row);
        return Collections.unmodifiableList(result);
    }
    public static void writeExcel(OutputStream out,List<Row> selection) throws IOException {
        RegistryExcel.write(out,selection);
    }
    public static void writeCsv(OutputStream out,List<Row> selection) throws IOException {
        RegistryExcel.writeCsv(out,selection);
    }
}
