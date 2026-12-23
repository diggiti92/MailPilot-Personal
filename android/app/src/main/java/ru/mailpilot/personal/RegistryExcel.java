package ru.mailpilot.personal;

import java.io.BufferedWriter;
import java.io.FilterOutputStream;
import java.io.IOException;
import java.io.OutputStream;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.zip.ZipEntry;
import java.util.zip.ZipOutputStream;

/** A single streaming worksheet. Text is always inlineStr, never an Excel formula. */
final class RegistryExcel {
    private RegistryExcel() {}
    private static final String XML="<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>";
    private static final String NS="http://schemas.openxmlformats.org/spreadsheetml/2006/main";
    private static final String REL="http://schemas.openxmlformats.org/officeDocument/2006/relationships";
    private static final String PACKAGE="http://schemas.openxmlformats.org/package/2006/relationships";
    private static final String TYPE="application/vnd.openxmlformats-officedocument.spreadsheetml.";
    private static final String[] HEAD={"Дата МСК","Время МСК","Направление","От кого / кому","Исх. №","Дата исх.","Шифр РД","Ревизия","Объект","О чём письмо"};
    private static final int[] WIDTHS={16,15,18,36,23,16,34,14,17,60};
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");

    static void writeCsv(OutputStream output,List<RegistryData.Row> rows) throws IOException {
        Writer csv=new BufferedWriter(new OutputStreamWriter(output,StandardCharsets.UTF_8));
        csv.write('\ufeff'); // Russian Excel detects UTF-8 and expects the regional separator.
        csvRow(csv,HEAD);
        for(RegistryData.Row row:rows) {
            csvRow(csv,new String[]{row.date,row.time,row.direction,row.party,row.number,row.docDate,
                    String.join(", ",row.codes),String.join(", ",revisions(row)),row.project,row.topic});
        }
        csv.flush();
    }

    private static List<String> revisions(RegistryData.Row row) {
        List<String> output=new ArrayList<>();
        for(String code:row.codes) {
            String value=row.revision(code);
            output.add(value.isEmpty()&&row.codes.size()>1?"—":value);
        }
        return output;
    }

    private static void csvRow(Writer out,String[] values) throws IOException {
        for(int i=0;i<values.length;i++) {
            if(i>0)out.write(';');
            String value=values[i].replace('\r',' ').replace('\n',' ').replace('\t',' ').replace("\u0000","");
            // Quoting alone does not stop a spreadsheet from evaluating a sender as a formula.
            int start=0;
            while(start<value.length()&&(Character.isSpaceChar(value.charAt(start))||
                    Character.isISOControl(value.charAt(start))||value.charAt(start)=='\ufeff'))start++;
            out.write('"');
            if(start<value.length()&&"=+-@".indexOf(value.charAt(start))!=-1)out.write('\'');
            out.write(value.replace("\"","\"\""));
            out.write('"');
        }
        out.write("\r\n");
    }

    static void write(OutputStream output,List<RegistryData.Row> rows) throws IOException {
        if(rows.size()>1048575)throw new IOException("Слишком много строк для одного листа Excel");
        FilterOutputStream borrowed=new FilterOutputStream(output){
            @Override public void write(byte[] b,int offset,int size)throws IOException{out.write(b,offset,size);}
            @Override public void close()throws IOException{flush();}
        };
        try(ZipOutputStream zip=new ZipOutputStream(borrowed)) {
            file(zip,"[Content_Types].xml","<Types xmlns=\"http://schemas.openxmlformats.org/package/2006/content-types\">"+
                    "<Default Extension=\"rels\" ContentType=\"application/vnd.openxmlformats-package.relationships+xml\"/>"+
                    "<Default Extension=\"xml\" ContentType=\"application/xml\"/>"+
                    "<Override PartName=\"/xl/workbook.xml\" ContentType=\""+TYPE+"sheet.main+xml\"/>"+
                    "<Override PartName=\"/xl/styles.xml\" ContentType=\""+TYPE+"styles+xml\"/>"+
                    "<Override PartName=\"/xl/worksheets/sheet1.xml\" ContentType=\""+TYPE+"worksheet+xml\"/></Types>");
            file(zip,"_rels/.rels","<Relationships xmlns=\""+PACKAGE+"\"><Relationship Id=\"rId1\" Type=\""+REL+
                    "/officeDocument\" Target=\"xl/workbook.xml\"/></Relationships>");
            file(zip,"xl/workbook.xml","<workbook xmlns=\""+NS+"\" xmlns:r=\""+REL+"\"><sheets><sheet name=\"Реестр переписки\" sheetId=\"1\" r:id=\"rId1\"/></sheets></workbook>");
            file(zip,"xl/_rels/workbook.xml.rels","<Relationships xmlns=\""+PACKAGE+"\"><Relationship Id=\"rId1\" Type=\""+REL+
                    "/worksheet\" Target=\"worksheets/sheet1.xml\"/><Relationship Id=\"rId2\" Type=\""+REL+"/styles\" Target=\"styles.xml\"/></Relationships>");
            file(zip,"xl/styles.xml",styles());
            zip.putNextEntry(new ZipEntry("xl/worksheets/sheet1.xml"));
            Writer xml=new BufferedWriter(new OutputStreamWriter(zip,StandardCharsets.UTF_8));
            xml.write(XML+"<worksheet xmlns=\""+NS+"\"><sheetViews><sheetView workbookViewId=\"0\"><pane ySplit=\"1\" topLeftCell=\"A2\" activePane=\"bottomLeft\" state=\"frozen\"/></sheetView></sheetViews><cols>");
            for(int i=0;i<WIDTHS.length;i++)xml.write("<col min=\""+(i+1)+"\" max=\""+(i+1)+"\" width=\""+WIDTHS[i]+"\" customWidth=\"1\"/>");
            xml.write("</cols><sheetData><row r=\"1\" ht=\"28\" customHeight=\"1\">");
            for(int i=0;i<HEAD.length;i++)text(xml,i,1,1,HEAD[i]);
            xml.write("</row>");
            int row=1;
            for(RegistryData.Row r:rows) {
                row++;
                int base=row%2==0?2:5;
                int lines=Math.max(r.codes.size(),Math.max(1+r.topic.length()/50,1+r.party.length()/28));
                xml.write("<row r=\""+row+"\" ht=\""+Math.min(400,Math.max(30,lines*16+6))+"\" customHeight=\"1\">");
                if(r.timestamp>0) {
                    ZonedDateTime stamp=Instant.ofEpochMilli(r.timestamp).atZone(MSK);
                    numeric(xml,"A"+row,base+1,Long.toString(stamp.toLocalDate().toEpochDay()+25569));
                    numeric(xml,"B"+row,base+2,Double.toString(stamp.toLocalTime().toSecondOfDay()/86400d));
                }else{ text(xml,0,row,base,"");text(xml,1,row,base,""); }
                text(xml,2,row,base,r.direction);
                text(xml,3,row,base,r.party);
                text(xml,4,row,base,r.number);
                if(!r.docDate.isEmpty()) {
                    try {
                        LocalDate original=LocalDate.parse(r.docDate,java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy",java.util.Locale.ROOT));
                        numeric(xml,"F"+row,base+1,Long.toString(original.toEpochDay()+25569));
                    }catch(java.time.DateTimeException ignored){text(xml,5,row,base,r.docDate);}
                }else text(xml,5,row,base,"");
                text(xml,6,row,base,String.join("\n",r.codes));
                text(xml,7,row,base,String.join("\n",revisions(r)));
                text(xml,8,row,base,r.project);
                text(xml,9,row,base,r.topic);
                xml.write("</row>");
            }
            xml.write("</sheetData><autoFilter ref=\"A1:J"+row+"\"/></worksheet>");
            xml.flush();
            zip.closeEntry();
        }
    }

    private static void file(ZipOutputStream zip,String name,String value)throws IOException {
        zip.putNextEntry(new ZipEntry(name));
        zip.write((XML+value).getBytes(StandardCharsets.UTF_8));
        zip.closeEntry();
    }
    private static void numeric(Writer xml,String cell,int style,String value)throws IOException {
        xml.write("<c r=\""+cell+"\" s=\""+style+"\"><v>"+value+"</v></c>");
    }
    private static void text(Writer xml,int col,int row,int style,String value)throws IOException {
        xml.write("<c r=\""+(char)('A'+col)+row+"\" s=\""+style+"\" t=\"inlineStr\"><is><t xml:space=\"preserve\">");
        for(int i=0;i<value.length()&&i<32766;) {
            int cp=value.codePointAt(i);
            i+=Character.charCount(cp);
            if(cp=='<')xml.write("&lt;");
            else if(cp=='>')xml.write("&gt;");
            else if(cp=='&')xml.write("&amp;");
            else if(cp==10||cp==9||cp==13||cp>=32 && cp<=0xd7ff||cp>=0xe000 && cp<=0xfffd)xml.write(cp);
            else if(cp>=0x10000)xml.write(Character.toChars(cp));
        }
        xml.write("</t></is></c>");
    }
    private static String styles() {
        StringBuilder s=new StringBuilder("<styleSheet xmlns=\""+NS+"\"><numFmts count=\"2\"><numFmt numFmtId=\"164\" formatCode=\"dd.mm.yyyy\"/><numFmt numFmtId=\"165\" formatCode=\"hh:mm\"/></numFmts>"+
            "<fonts count=\"2\"><font><sz val=\"11\"/><color rgb=\"FF1E3930\"/><name val=\"Calibri\"/></font><font><b/><sz val=\"11\"/><color rgb=\"FFFFFFFF\"/><name val=\"Calibri\"/></font></fonts>"+
            "<fills count=\"4\"><fill><patternFill patternType=\"none\"/></fill><fill><patternFill patternType=\"gray125\"/></fill>"+
            "<fill><patternFill patternType=\"solid\"><fgColor rgb=\"FF17644E\"/><bgColor indexed=\"64\"/></patternFill></fill>"+
            "<fill><patternFill patternType=\"solid\"><fgColor rgb=\"FFEBF5F1\"/><bgColor indexed=\"64\"/></patternFill></fill></fills>"+
            "<borders count=\"1\"><border><left/><right/><top/><bottom/><diagonal/></border></borders>"+
            "<cellStyleXfs count=\"1\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\"/></cellStyleXfs>"+
            "<cellXfs count=\"8\"><xf numFmtId=\"0\" fontId=\"0\" fillId=\"0\" borderId=\"0\" xfId=\"0\"/>"+
            "<xf numFmtId=\"0\" fontId=\"1\" fillId=\"2\" borderId=\"0\" xfId=\"0\" applyFont=\"1\" applyFill=\"1\" applyAlignment=\"1\"><alignment vertical=\"center\" horizontal=\"left\"/></xf>");
        for(int fill:new int[]{0,3})for(int number:new int[]{0,164,165})
            s.append("<xf numFmtId=\"").append(number).append("\" fontId=\"0\" fillId=\"").append(fill)
              .append("\" borderId=\"0\" xfId=\"0\" applyNumberFormat=\"1\" applyFill=\"1\" applyAlignment=\"1\"><alignment vertical=\"center\" horizontal=\"left\" wrapText=\"1\"/></xf>");
        return s.append("</cellXfs><cellStyles count=\"1\"><cellStyle name=\"Normal\" xfId=\"0\" builtinId=\"0\"/></cellStyles></styleSheet>").toString();
    }
}
