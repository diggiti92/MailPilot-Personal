"""Mailbox-local project labels. No server folders are created by selecting a label."""
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox

UNTAGGED = 'Без объекта'


def project_name(record):
    name = (record.get('project') or '').strip()
    return '' if name in (UNTAGGED, 'Проверить') else name


def project_choices(owner):
    names = {project_name(row) for row in owner.records.values()}
    names.update(project_name(row) for row in owner.personal_tasks.values())
    from profile_runtime import policy
    if policy:
        names.update(policy.PROJECTS)
    return [UNTAGGED, *sorted(names - {''}, key=str.casefold)]


def configure_entry(combo, choices=None):
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    combo.setAccessibleName('Объект')
    combo.setToolTip('Введите своё название объекта или выберите его из списка.')
    combo.lineEdit().setMaxLength(80)
    combo.addItems(choices or [UNTAGGED])
    combo.setMinimumContentsLength(12)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)


def populate_projects(owner):
    names = project_choices(owner)
    if getattr(owner, '_project_choices', None) == names:
        return
    owner._project_choices = names
    for combo in (owner.mail_conditions.project, owner.registry_project, owner.tasks_page.project, owner.project):
        selected = combo.currentText()
        with QSignalBlocker(combo):
            combo.clear()
            if not combo.isEditable():
                combo.addItem('Все объекты', '')
            for name in names:
                combo.addItem(name, name)
            if selected:
                combo.setCurrentText(selected)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
    owner.mail_conditions.indicate()
