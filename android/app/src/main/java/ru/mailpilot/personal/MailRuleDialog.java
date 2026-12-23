package ru.mailpilot.personal;

import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.text.InputFilter;
import android.text.InputType;
import android.text.TextUtils;
import android.view.Gravity;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.List;
import org.json.JSONArray;
import org.json.JSONObject;

/** Settings for this device. Saving or enabling a rule never reprocesses old mail. */
final class MailRuleDialog {
    private final MailLayout ui;
    private final MobileStore store;
    private final LinearLayout list;

    private MailRuleDialog(MailLayout ui, MobileStore store) {
        this.ui = ui;
        this.store = store;
        list = ui.column();
        ui.pad(list, 14, 12);
    }

    static void show(MailLayout ui, MobileStore store) {
        MailRuleDialog rules = new MailRuleDialog(ui, store);
        AlertDialog dialog = new AlertDialog.Builder(ui)
                .setTitle("Правила для новых писем")
                .setView(rules.scroll(rules.list))
                .setNegativeButton("Закрыть", null)
                .setPositiveButton("Создать правило", null)
                .show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> rules.edit(-1, new JSONObject()));
        rules.refresh();
    }

    private ScrollView scroll(LinearLayout body) {
        ScrollView view = new ScrollView(ui);
        view.setBackgroundColor(ui.CANVAS);
        view.addView(body, MailLayout.FILL, MailLayout.WRAP);
        return view;
    }

    private void error(Exception e) {
        String message = e.getMessage();
        new AlertDialog.Builder(ui).setTitle("Правила для новых писем")
                .setMessage(TextUtils.isEmpty(message) ? "Не удалось изменить правила." : message)
                .setPositiveButton("Закрыть", null).show();
    }

    private void refresh() {
        list.removeAllViews();
        list.addView(ui.label("Сработает первое подходящее включённое правило. "
                + "Правила на этом телефоне и на ПК настраиваются отдельно.", 14, ui.MUTED, false));
        try {
            String warning = store.ruleError();
            if (!TextUtils.isEmpty(warning)) {
                ui.gap(list, 10);
                TextView text = ui.label(warning, 14, ui.AMBER, false);
                text.setBackground(ui.shape(ui.PALE_AMBER, 10));
                ui.pad(text, 12, 10);
                list.addView(text);
            }
            JSONArray rows = store.rules();
            if (rows.length() == 0) {
                ui.gap(list, 14);
                LinearLayout empty = ui.card(list);
                empty.addView(ui.label("Правил пока нет", 17, ui.INK, true));
                ui.gap(empty, 5);
                empty.addView(ui.label("Например, можно отмечать важными новые письма со словом "
                        + "«совещание» в теме.", 14, ui.MUTED, false));
            }
            for (int i = 0; i < rows.length(); i++) row(i, rows.getJSONObject(i));
            ui.gap(list, 12);
            list.addView(ui.label("Обрабатываются только новые входящие после первой загрузки. "
                    + "Создание, изменение и включение правила не затронут старые письма.", 13, ui.MUTED, false));
        } catch (Exception e) {
            error(e);
        }
    }

    private void row(int index, JSONObject item) {
        ui.gap(list, 12);
        LinearLayout card = ui.card(list);
        LinearLayout head = ui.row();
        String name = item.optString("name");
        boolean enabled = item.optBoolean("enabled");
        ui.grow(head, ui.label((index + 1) + ". " + name, 16, ui.INK, true));
        Switch toggle = new Switch(ui);
        toggle.setChecked(enabled);
        toggle.setContentDescription((enabled ? "Отключить " : "Включить ") + name);
        toggle.setMinHeight(ui.dp(48));
        toggle.setMinWidth(ui.dp(48));
        toggle.setOnClickListener(v -> {
            // Keep the persisted state visible while confirming server changes.
            toggle.setChecked(enabled);
            try {
                JSONObject changed = new JSONObject(item.toString()).put("enabled", !enabled);
                save(index, changed, null);
            } catch (Exception e) {
                error(e);
            }
        });
        head.addView(toggle);
        card.addView(head);
        card.addView(ui.label(conditions(item), 14, ui.MUTED, false));
        ui.gap(card, 6);
        card.addView(ui.label(actions(item), 14, enabled ? ui.TEAL : ui.MUTED, true));
        ui.gap(card, 10);
        LinearLayout buttons = ui.row();
        ui.grow(buttons, ui.button("Изменить", ui.TEAL, ui.LIGHT_TEAL, () -> edit(index, item)));
        ui.gap(buttons, 4);
        ui.grow(buttons, ui.button("Удалить", ui.MUTED, ui.PAPER, () ->
                new AlertDialog.Builder(ui).setTitle("Удалить правило?")
                        .setMessage("«" + name + "»\n\nУже обработанные письма не изменятся.")
                        .setNegativeButton("Отмена", null)
                        .setPositiveButton("Удалить", (d, which) -> {
                            try {
                                store.removeRule(index);
                                refresh();
                            } catch (Exception e) {
                                error(e);
                            }
                        }).show()));
        card.addView(buttons);
    }

    private static String conditions(JSONObject rule) {
        List<String> lines = new ArrayList<>();
        if (!rule.optString("sender").isEmpty()) lines.add("От кого · " + rule.optString("sender"));
        if (!rule.optString("subject").isEmpty()) lines.add("Тема · " + rule.optString("subject"));
        if (!rule.optString("contains").isEmpty()) lines.add("В письме · " + rule.optString("contains"));
        return TextUtils.join("\n", lines);
    }

    private static String actions(JSONObject rule) {
        List<String> lines = new ArrayList<>();
        if (!rule.optString("project").isEmpty()) lines.add("Объект «" + rule.optString("project") + "»");
        if (rule.optBoolean("important")) lines.add("Важное");
        if (rule.optBoolean("read")) lines.add("Прочитано");
        if (!rule.optString("folder").isEmpty()) lines.add("В папку «" + rule.optString("folder") + "»");
        return TextUtils.join(" · ", lines);
    }

    private EditText field(LinearLayout body, String label, String hint, String value, int limit) {
        ui.gap(body, 10);
        TextView caption = ui.label(label, 14, ui.MUTED, true);
        body.addView(caption);
        ui.gap(body, 4);
        EditText text = ui.input(hint, value, InputType.TYPE_CLASS_TEXT, false);
        text.setId(android.view.View.generateViewId());
        caption.setLabelFor(text.getId());
        text.setFilters(new InputFilter[] { new InputFilter.LengthFilter(limit) });
        body.addView(text);
        return text;
    }

    private CheckBox option(LinearLayout body, String title, boolean selected) {
        CheckBox check = new CheckBox(ui);
        check.setText(title);
        check.setTextColor(ui.INK);
        check.setButtonTintList(ColorStateList.valueOf(ui.TEAL));
        check.setMinHeight(ui.dp(48));
        check.setChecked(selected);
        body.addView(check);
        return check;
    }

    private void edit(int index, JSONObject rule) {
        LinearLayout body = ui.column();
        ui.pad(body, 16, 10);
        EditText name = field(body, "Название правила", "Например, совещания", rule.optString("name"), 80);
        CheckBox enabled = option(body, "Правило включено", rule.optBoolean("enabled", true));
        ui.divider(body);
        ui.section(body, "Условия");
        body.addView(ui.label("Заполните хотя бы одно поле. Все указанные фрагменты должны совпасть. "
                + "Регистр букв не важен.", 14, ui.MUTED, false));
        EditText sender = field(body, "От кого", "Часть имени или адреса", rule.optString("sender"), 200);
        ui.gap(body, 5);
        body.addView(ui.label("Проверяем отправителя и автора пересланного письма.", 13, ui.MUTED, false));
        EditText subject = field(body, "Тема", "Слово или фраза", rule.optString("subject"), 300);
        EditText contains = field(body, "В письме", "Что искать", rule.optString("contains"), 300);
        ui.gap(body, 5);
        body.addView(ui.label("В теме, тексте, имени вложения или распознанном тексте PDF.", 13, ui.MUTED, false));
        ui.section(body, "На этом телефоне");
        EditText project = field(body, "Назначить объект", "Название или метка", rule.optString("project"), 80);
        CheckBox important = option(body, "Отметить важным", rule.optBoolean("important"));
        ui.divider(body);
        ui.section(body, "В почтовом ящике");
        CheckBox read = option(body, "Пометить прочитанным", rule.optBoolean("read"));
        String[] folder = { rule.optString("folder") };
        TextView move = ui.button(folderLabel(folder[0]), ui.TEAL, ui.LIGHT_TEAL, () -> {});
        move.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
        move.setOnClickListener(v -> chooseFolder(move, folder));
        body.addView(move, MailLayout.FILL, MailLayout.WRAP);
        ui.gap(body, 8);
        body.addView(ui.label("Перенос и отметка прочтения видны на всех устройствах.", 13, ui.MUTED, false));
        ui.gap(body, 8);
        AlertDialog dialog = new AlertDialog.Builder(ui)
                .setTitle(index == -1 ? "Новое правило" : "Изменить правило")
                .setView(scroll(body)).setNegativeButton("Отмена", null).setPositiveButton("Сохранить", null).show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            if (value(name).isEmpty()) {
                name.setError("Введите название правила");
                name.requestFocus();
                return;
            }
            if (value(sender).isEmpty() && value(subject).isEmpty() && value(contains).isEmpty()) {
                sender.setError("Укажите хотя бы одно условие");
                sender.requestFocus();
                return;
            }
            if (value(project).isEmpty() && !important.isChecked() && !read.isChecked() && folder[0].isEmpty()) {
                project.setError("Выберите хотя бы одно действие");
                project.requestFocus();
                return;
            }
            try {
                JSONObject data = new JSONObject()
                        .put("name", value(name)).put("enabled", enabled.isChecked())
                        .put("sender", value(sender)).put("subject", value(subject)).put("contains", value(contains))
                        .put("project", value(project)).put("important", important.isChecked())
                        .put("read", read.isChecked()).put("folder", folder[0]);
                save(index, data, dialog);
            } catch (Exception e) {
                error(e);
            }
        });
    }

    private static String value(EditText field) {
        return field.getText().toString().trim();
    }

    private static String folderLabel(String name) {
        return name.isEmpty() ? "Не перемещать  ▾" : "В папку «" + name + "»  ▾";
    }

    private void chooseFolder(TextView control, String[] selection) {
        try {
            List<String> folders = new ArrayList<>(store.ruleFolders());
            folders.add(0, "");
            String[] options = folders.toArray(new String[0]);
            options[0] = "Не перемещать";
            new AlertDialog.Builder(ui).setTitle(folders.size() == 1
                            ? "Доступных папок пока нет. Обновите почту." : "Переместить в папку")
                    .setSingleChoiceItems(options, folders.indexOf(selection[0]), (d, which) -> {
                        selection[0] = folders.get(which);
                        control.setText(folderLabel(selection[0]));
                        d.dismiss();
                    }).setNegativeButton("Отмена", null).show();
        } catch (Exception e) {
            error(e);
        }
    }

    private void save(int index, JSONObject rule, AlertDialog editor) {
        Runnable apply = () -> {
            try {
                store.saveRule(index, rule);
                if (editor != null) editor.dismiss();
                refresh();
            } catch (Exception e) {
                error(e);
            }
        };
        String folder = rule.optString("folder");
        boolean read = rule.optBoolean("read");
        if ((!read && folder.isEmpty()) || (editor == null && !rule.optBoolean("enabled"))) {
            apply.run();
            return;
        }
        String action = read ? "помечать прочитанными" : "";
        if (!folder.isEmpty()) action += (read ? " и " : "") + "переносить в папку «" + folder + "»";
        String message = "«" + rule.optString("name") + "»\n" + conditions(rule)
                + "\n\nПри включённом правиле MailPilot будет автоматически " + action
                + " подходящие новые письма. Изменения будут видны на всех устройствах.";
        if (!rule.optBoolean("enabled")) message += "\n\nПравило сохранится выключенным.";
        new AlertDialog.Builder(ui).setTitle("Подтвердите действия в ящике")
                .setMessage(message).setNegativeButton("Отмена", null)
                .setPositiveButton(editor == null ? "Включить" : "Сохранить", (d, which) -> apply.run()).show();
    }
}
