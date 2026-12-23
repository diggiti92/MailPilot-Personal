package ru.mailpilot.personal;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Derive tasks from cached mail on every refresh. Never rewrite a letter to apply a notice. */
class TaskModel {
    static final ZoneId MSK = ZoneId.of("Europe/Moscow");
    static final String TODO = "Открыта", ACTIVE = "В работе", WAITING = "Ожидаю ответ", DONE = "Готово";
    static final String[] STATES = {TODO, ACTIVE, WAITING, DONE};
    static final String[] LABELS = {"К работе", "В работе", "Ожидаю ответа", "Выполнено"};
    private static final Pattern ADDRESS = Pattern.compile("[^<>\\s,;]+@[^<>\\s,;]+");
    private static final Pattern REF = Pattern.compile("<[^<>]+>");
    private static final Pattern DISTINCTIVE = Pattern.compile("[а-яa-z]{3,}");

    static int index(String state) {
        for (int i=0; i<STATES.length; i++) if (STATES[i].equals(state)) return i;
        return 0;
    }

    static String first(String... values) {
        for (String value : values) if (value != null && !value.trim().isEmpty()) return value.trim();
        return "";
    }

    static LocalDate received(JSONObject source) {
        long stamp = source.optLong("timestamp");
        return stamp > 0 ? Instant.ofEpochMilli(stamp).atZone(MSK).toLocalDate() : null;
    }

    static String address(String from) {
        String sender = from.toLowerCase(Locale.ROOT).trim();
        Matcher matcher = ADDRESS.matcher(sender);
        return matcher.find() ? matcher.group() : sender;
    }

    static final class Item {
        final String id;
        String title, kind, project, state, due, notes;
        String eventDate = "", time = "", sender = "", organizer = "", topic = "", link = "";
        boolean cancelled, moved, manualDue, important, proposed;
        final JSONObject message;
        final List<JSONObject> sources = new ArrayList<>();
        final List<JSONObject> messages = new ArrayList<>();

        Item(JSONObject source, boolean personal) {
            id = source.optString("id");
            project = source.optString("project");
            important = source.optBoolean("important");
            due = source.optString("dueDate");
            message = personal ? null : source;
            state = STATES[index(source.optString("taskState"))];
            if (personal) {
                kind = "Личная задача";
                title = source.optString("title");
                notes = source.optString("notes");
                manualDue = !due.isEmpty();
                return;
            }
            boolean meeting = source.optBoolean("invitation");
            kind = source.optBoolean("review") ? MailRules.REVIEW
                    : meeting ? (MailRules.COMMISSION.equals(source.optString("category"))
                            ? MailRules.COMMISSION : MailRules.MEETING) : "Поручение";
            String subject = source.optString("subject").trim();
            title = MeetingNotice.PREFIX.matcher(subject).replaceFirst("");
            sender = first(source.optString("contractor"), source.optString("originalSender"), source.optString("from"));
            manualDue = source.optBoolean("manualDue");
            String body = MeetingNotice.currentBody(subject,source.optString("body"));
            notes = first(source.optString("summary"),source.optString("action"),body);
            if (MailRules.REVIEW.equals(kind) && !source.optString("code").isEmpty()) {
                String revision = source.optString("revision");
                title = source.optString("code") + (revision.isEmpty() ? "" : " · рев. " + revision);
            }
            if (meeting) schedule(source,subject,body);
            title = first(title,kind);
            sources.add(source);
            messages.add(source);
        }

        boolean personal() { return message == null; }
        boolean done() { return DONE.equals(state); }
        String sortDay() { return first(due,eventDate,"9999-12-31"); }
        boolean late(String today) { return !done() && sortDay().compareTo(today)<0; }

        private void schedule(JSONObject source, String subject, String body) {
            organizer = address(first(source.optString("originalSender"),source.optString("from")));
            topic = MeetingNotice.topic(title);
            title = MeetingNotice.cleanTitle(title);
            eventDate = source.optString("eventDate");
            time = source.optString("eventTime");
            LocalDate day = received(source);
            MeetingNotice.Slot slot = MeetingNotice.slot(body,day);
            if (!slot.ambiguous) {
                eventDate = first(slot.day,eventDate);
                time = first(slot.time,time);
            }
            if (!MeetingNotice.REPLY.matcher(subject).find() && (eventDate.isEmpty() || time.isEmpty())) {
                slot = MeetingNotice.slot(subject,day);
                if (!slot.ambiguous) {
                    eventDate = first(eventDate,slot.day);
                    time = first(time,slot.time);
                }
            }
            if (!manualDue && !eventDate.isEmpty()) due = eventDate;
            link = MeetingNotice.link(body);
            proposed = MeetingNotice.PROPOSED.matcher(body).find();
            notes = first(body,notes);
        }

        void attach(JSONObject source, MeetingNotice notice, Item repeat) {
            sources.add(source);
            messages.add(source);
            if (source.optBoolean("manualDue")) {
                manualDue = true;
                due = source.optString("dueDate");
            }
            String saved = source.optString("taskState");
            if (index(saved)>0 && !done()) state = saved;
            String body = MeetingNotice.currentBody(source.optString("subject"),source.optString("body"));
            if (notice != null) {
                cancelled = notice.cancel;
                if (cancelled) state = DONE;
                else {
                    moved = true;
                    eventDate = first(notice.replacement.day,eventDate);
                    time = first(notice.replacement.time,time);
                    link = first(MeetingNotice.link(body),link);
                }
                notes = first(body,source.optString("subject"),notes);
            } else {
                eventDate = first(repeat.eventDate,eventDate);
                time = first(repeat.time,time);
                link = first(repeat.link,link);
                proposed = repeat.proposed;
                notes = first(repeat.notes,notes);
            }
            if (!manualDue && !eventDate.isEmpty()) due = eventDate;
        }
    }

    static final Comparator<Item> ORDER = Comparator.comparing(Item::done)
            .thenComparing(Item::sortDay).thenComparing(t -> first(t.time,"99:99"))
            .thenComparing(t -> !t.important).thenComparing(t -> t.title,String.CASE_INSENSITIVE_ORDER)
            .thenComparing(t -> t.id);

    static Item find(List<Item> items, String messageId) {
        if (messageId == null || messageId.isEmpty()) return null;
        for (Item item : items) {
            if (item.id.equals(messageId)) return item;
            for (JSONObject source : item.sources)
                if (messageId.equals(source.optString("id"))) return item;
        }
        return null;
    }

    private static Item parent(JSONObject source, Map<String,Item> anchors) {
        String reply = source.optString("inReplyTo");
        Item result = anchors.get(reply);
        if (result != null) return result;
        for (String refs : new String[]{reply,source.optString("references")}) {
            Matcher m = REF.matcher(refs);
            while (m.find()) {
                Item possible = anchors.get(m.group());
                if (possible != null) result = possible;
            }
            if (result != null) return result;
        }
        return null;
    }

    private static boolean disagree(String a, String b) {
        return !a.isEmpty() && !b.isEmpty() && !a.equals(b);
    }

    private static String known(String project) {
        return MailRules.NO_PROJECT.equals(project) ? "" : project.toLowerCase(Locale.ROOT);
    }

    private static boolean compatible(Item item, JSONObject source, String who, String topic, MeetingNotice change) {
        if (item.cancelled || who.isEmpty() || !item.organizer.equals(who)
                || disagree(known(item.project),known(source.optString("project"))) || disagree(topic,item.topic)
                || disagree(change.old.day,item.eventDate) || disagree(change.old.time,item.time)) return false;
        LocalDate received = received(source);
        return received != null && (!change.old.day.isEmpty() || item.eventDate.isEmpty()
                || item.eventDate.compareTo(received.toString()) >= 0);
    }

    private static Item target(List<Item> meetings, Item parent, JSONObject source, MeetingNotice notice) {
        String who = address(first(source.optString("originalSender"),source.optString("from")));
        String topic = MeetingNotice.topic(MeetingNotice.PREFIX.matcher(source.optString("subject")).replaceFirst(""));
        if (parent != null) return compatible(parent,source,who,topic,notice) ? parent : null;
        Item found = null;
        for (Item candidate : meetings) {
            if (!compatible(candidate,source,who,topic,notice) || candidate.eventDate.isEmpty()) continue;
            boolean sameSlot = candidate.eventDate.equals(notice.old.day) && !candidate.time.isEmpty()
                    && candidate.time.equals(notice.old.time);
            if (!sameSlot && !(DISTINCTIVE.matcher(topic).find() && topic.equals(candidate.topic))) continue;
            if (found != null) return null;
            found = candidate;
        }
        return found;
    }

    private static boolean duplicate(Item a, Item b, boolean threaded) {
        if (a.cancelled || a.organizer.isEmpty() || !a.organizer.equals(b.organizer)
                || !a.topic.equals(b.topic) || !a.project.equalsIgnoreCase(b.project)
                || disagree(a.eventDate,b.eventDate) || disagree(a.link,b.link)) return false;
        String day = first(a.eventDate,b.eventDate);
        if (day.isEmpty()) return false;
        LocalDate received = received(b.message);
        boolean sameDay = received != null && received.equals(received(a.message));
        boolean dated = !a.eventDate.isEmpty() && !b.eventDate.isEmpty();
        if (!dated && (!sameDay || !day.equals(received.toString()))) return false;
        boolean link = !a.link.isEmpty() && a.link.equals(b.link);
        if (!threaded && !link && !DISTINCTIVE.matcher(a.topic).find()) return false;
        if (a.time.isEmpty() || b.time.isEmpty()) return threaded && dated && link;
        return a.time.equals(b.time) && (dated || threaded || link)
                || sameDay && a.proposed && MeetingNotice.ACTIVE.matcher(b.notes).find();
    }

    static List<Item> fromMail(JSONArray messages, String sentFolder) {
        List<JSONObject> events = new ArrayList<>();
        List<Item> result = new ArrayList<>(), meetings = new ArrayList<>();
        Map<String,Item> anchors = new HashMap<>();
        for (int i=0; i<messages.length(); ++i) {
            JSONObject source = messages.optJSONObject(i);
            if (source == null || source.optBoolean("taskOff")) continue;
            boolean sent = source.optBoolean("outgoing") || !sentFolder.isEmpty()
                    && sentFolder.equalsIgnoreCase(source.optString("folder"));
            boolean task = !source.optString("taskState").isEmpty() || source.optBoolean("review") || source.optBoolean("invitation");
            if (sent) {
                if (!source.optString("taskState").isEmpty()) result.add(new Item(source,false));
                continue;
            }
            if (source.optBoolean("review") || MailRules.COMMISSION.equals(source.optString("category"))) {
                if (task) result.add(new Item(source,false));
            } else if (task || !source.optString("inReplyTo").isEmpty() || !source.optString("references").isEmpty()
                    || MeetingNotice.possible(source.optString("subject")) || MeetingNotice.possible(source.optString("body"))) {
                events.add(source);
            }
        }
        events.sort(Comparator.comparingLong((JSONObject j) -> j.optLong("timestamp"))
                .thenComparingLong(j -> j.optLong("uid")).thenComparing(j -> j.optString("id")));
        for (JSONObject source : events) {
            Item parent = parent(source,anchors);
            String subject = source.optString("subject"), body = MeetingNotice.currentBody(subject,source.optString("body"));
            String mid = source.optString("messageId");
            MeetingNotice change = MeetingNotice.parse(subject,body,received(source));
            Item linked = null;
            if (change != null) {
                linked = target(meetings,parent,source,change);
                if (linked != null) linked.attach(source,change,null);
            } else if (parent != null && MeetingNotice.possible(body) && !MeetingNotice.ACTIVE.matcher(body).find()) {
                linked = parent;
                linked.messages.add(source);
            } else if (source.optBoolean("invitation")) {
                Item current = new Item(source,false);
                for (Item previous : meetings) {
                    if (!duplicate(previous,current,parent==previous)) continue;
                    if (linked != null) { linked=null; break; }
                    linked = previous;
                }
                if (linked != null) linked.attach(source,null,current);
                else {
                    linked = current;
                    result.add(current);
                    meetings.add(current);
                }
            } else if (!source.optString("taskState").isEmpty()) {
                result.add(new Item(source,false));
            }
            if (linked == null && parent != null) {
                linked = parent;
                parent.messages.add(source);
            }
            if (!mid.isEmpty() && linked != null) anchors.put(mid,linked);
        }
        Collections.sort(result,ORDER);
        return result;
    }
}
