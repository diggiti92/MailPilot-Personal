package ru.mailpilot.personal;

/** Matches the desktop theme tokens. */
final class PhoneTheme {
    final String key, label;
    final int[] colors;
    PhoneTheme(String key,String label,int... colors) {
        this.key=key; this.label=label; this.colors=colors;
    }
    static final PhoneTheme[] ALL = {
        new PhoneTheme("sage","Шалфей", 0xffe9efec, 0xfff7faf7, 0xff203936, 0xff57cfb4, 0xff213631, 0xff4c645d, 0xffcedbd5, 0xff136957, 0xffdceee5, 0xffeef5f1, 0xff265f8c, 0xffdfedf6, 0xff754904, 0xfff9edcc, 0xffffffff),
        new PhoneTheme("linen","Бумага", 0xfff0ede6, 0xfffcf9f1, 0xff403b33, 0xffe5b47a, 0xff332e26, 0xff685f4e, 0xffddd5c5, 0xff815421, 0xfff4e6cd, 0xfff7f1e4, 0xff2f5c80, 0xffe1ebef, 0xff81451d, 0xfffae3c9, 0xffffffff),
        new PhoneTheme("fog","Туман", 0xffe6edf5, 0xfff6f9fd, 0xff1d3048, 0xff94bdf6, 0xff203048, 0xff50647c, 0xffd0dbe8, 0xff315e97, 0xffdfeafa, 0xffeaf1fa, 0xff1c5f8e, 0xffddebf7, 0xff784903, 0xfff8e9c8, 0xffffffff),
        new PhoneTheme("graphite","Графит", 0xff1e242a, 0xff282f36, 0xff171d22, 0xff82d8c6, 0xffe7edf0, 0xffb1bfcb, 0xff414c55, 0xff8ddccc, 0xff304c4d, 0xff2e3942, 0xff9ccfff, 0xff31465a, 0xffffdb9a, 0xff58462b, 0xff102c27),
        new PhoneTheme("classic","Классика", 0xfff2f5f9, 0xffffffff, 0xff13253b, 0xff22c0ae, 0xff15283e, 0xff53687e, 0xffdce4ec, 0xff08776f, 0xffddf3ef, 0xffedf5ff, 0xff1262b2, 0xffe2effd, 0xff774802, 0xfffff1ce, 0xffffffff)
    };
    static PhoneTheme find(String key) {
        for (PhoneTheme theme:ALL) if (theme.key.equals(key)) return theme;
        return ALL[0];
    }
}
