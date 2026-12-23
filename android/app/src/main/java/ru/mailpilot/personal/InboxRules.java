package ru.mailpilot.personal;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.text.Normalizer;
import java.util.List;
import java.util.Locale;

/** Explicitly configured, mailbox-local rules, evaluated against newly delivered messages only. */
final class InboxRules {
    private static String text(JSONObject rule, String key, int limit) {
        String value=rule.optString(key,"").trim();
        if (value.length()>limit || value.codePoints().anyMatch(Character::isISOControl))
            throw new IllegalArgumentException("Проверьте длину полей. Переносы строк не допускаются.");
        return value;
    }

    static JSONObject normalized(JSONObject item, List<String> destinations, long now) throws JSONException {
        JSONObject rule=new JSONObject()
             .put("name",text(item,"name",80))
             .put("enabled",item.optBoolean("enabled",true))
             .put("sender",text(item,"sender",200))
             .put("subject",text(item,"subject",300))
             .put("contains",text(item,"contains",300))
             .put("project",text(item,"project",80))
             .put("important",item.optBoolean("important"))
             .put("read",item.optBoolean("read"))
             .put("folder",text(item,"folder",240))
             .put("since",now);
        if (rule.getString("name").isEmpty())
            throw new IllegalArgumentException("Укажите название правила.");
        if (rule.getString("sender").isEmpty() && rule.getString("subject").isEmpty() && rule.getString("contains").isEmpty())
            throw new IllegalArgumentException("Заполните хотя бы одно условие.");
        String project=rule.getString("project"), folder=rule.getString("folder");
        if (project.isEmpty() && folder.isEmpty() && !rule.getBoolean("important") && !rule.getBoolean("read"))
            throw new IllegalArgumentException("Выберите хотя бы одно действие.");
        if (!project.isEmpty() && !MailRules.validProject(project))
            throw new IllegalArgumentException("Проверьте название объекта.");
        if (rule.getBoolean("enabled") && !folder.isEmpty() && (!safeFolder(folder) || !destinations.contains(folder)))
            throw new IllegalArgumentException("Выберите существующую рабочую папку. Системные папки недоступны.");
        return rule;
    }

    /** Reject special server roles even when the translated mailbox name looks harmless. */
    static boolean ordinaryAttributes(String[] flags) {
        if (flags==null) return false;
        for(String flag:flags) {
            switch(flag.toLowerCase(Locale.ROOT)) {
                case "\\haschildren": case "\\hasnochildren": case "\\marked": case "\\unmarked":
                case "\\noinferiors": case "\\subscribed": break;
                default: return false;
            }
        }
        return true;
    }

    static boolean safeFolder(String folder) {
        if (folder==null || folder.length()>240 || !folder.equals(folder.trim()) || folder.codePoints().anyMatch(Character::isISOControl))
            return false;
        String normal=Normalizer.normalize(folder,Normalizer.Form.NFKC).toLowerCase(Locale.ROOT)
            .replace('ё','е').replaceAll("[^\\p{L}\\p{N}]","");
        if (normal.isEmpty()) return false;
        String[] blocked={"mailpilot","inbox","trash","junk","spam","draft","deleted","outbox","sent","archive",
                "allmail","flagged","important","входящ","отправлен","исходящ","спам","чернов","удален","корзин",
                "нежелател","архив","всяпочта","всеписьма","помечен","очистк"};
        for(String word:blocked) if(normal.contains(word)) return false;
        return true;
    }

    private static String fold(String value) { return value.toLowerCase(Locale.ROOT); }

    static JSONObject first(JSONArray rules, JSONObject item, long received, String pdf) {
        if (!"INBOX".equalsIgnoreCase(item.optString("folder")) || item.optBoolean("outgoing") ||
                received<=0 || rules.length()==0) return null;
        String sender=fold(item.optString("from"));
        String original=fold(item.optString("originalSender"));
        String organization=fold(item.optString("contractor"));
        String title=fold(item.optString("subject"));
        String all=null;
        for(int i=0;i<rules.length();i++) {
            JSONObject rule=rules.optJSONObject(i);
            if(rule==null || !rule.optBoolean("enabled") || rule.optLong("since")<=0 || received<=rule.optLong("since"))
                continue;
            String from=fold(rule.optString("sender")), subject=fold(rule.optString("subject")), term=fold(rule.optString("contains"));
            if (from.isEmpty() && subject.isEmpty() && term.isEmpty()) continue;
            if (!(sender.contains(from)||original.contains(from)||organization.contains(from)) || !title.contains(subject)) continue;
            if (!term.isEmpty()) {
                if (all==null) {
                    StringBuilder content=new StringBuilder(title).append('\n').append(item.optString("body"));
                    JSONArray parts=item.optJSONArray("parts");
                    if (parts!=null) for(int j=0;j<parts.length();j++) {
                        JSONObject part=parts.optJSONObject(j);
                        if(part!=null)content.append('\n').append(part.optString("name"));
                    }
                    all=fold(content.append('\n').append(pdf).toString());
                }
                if (!all.contains(term)) continue;
            }
            return rule;
        }
        return null;
    }

    static void label(JSONObject row,JSONObject rule) throws JSONException {
        String project=rule.optString("project");
        if (!project.isEmpty()) row.put("project",project).put("ruleProject",project);
        if (rule.optBoolean("important")) row.put("important",true);
    }

    static void retain(JSONObject row, JSONObject previous) throws JSONException {
        if (previous==null) return;
        String project=previous.optString("ruleProject");
        if (!project.isEmpty()) row.put("project",project).put("ruleProject",project);
        if (previous.optBoolean("important")) row.put("important",true);
    }
}
