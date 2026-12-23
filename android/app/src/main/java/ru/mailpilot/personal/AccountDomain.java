package ru.mailpilot.personal;

import java.util.Locale;

/** Never send an unfamiliar provider's password to the default IMAP host without confirmation. */
final class AccountDomain {
    enum Kind { MAIL, CUSTOM, OTHER }

    static Kind classify(String account) {
        int at = account.lastIndexOf('@');
        if (at <= 0 || at != account.indexOf('@') || at == account.length()-1) return Kind.OTHER;
        String domain = account.substring(at+1).toLowerCase(Locale.ROOT);
        switch (domain) {
            case "mail.ru": case "inbox.ru": case "bk.ru": case "list.ru": case "internet.ru":
                return Kind.MAIL;
            case "gmail.com": case "googlemail.com": case "ya.ru": case "yandex.ru":
            case "yandex.com": case "yandex.by": case "yandex.kz": case "yandex.ua":
            case "yahoo.com": case "outlook.com": case "hotmail.com": case "live.com":
            case "icloud.com": case "me.com": case "mac.com": case "rambler.ru":
            case "proton.me": case "protonmail.com": case "pm.me": case "aol.com":
                return Kind.OTHER;
            default:
                // A custom domain can be hosted on VK WorkSpace. No external lookup.
                return Kind.CUSTOM;
        }
    }

    private AccountDomain() {}
}
