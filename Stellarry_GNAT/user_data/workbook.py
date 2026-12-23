import io, re, zipfile
from xml.sax.saxutils import escape


def workbook_bytes(rows):
    """Write text as inline strings, preserving portal zeros and preventing formula injection."""
    headers = ["序号", "星球名称", "分数", "评级", "类别", "周目", "传送门坐标", "收录时间"]
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    def cell(col, number, value, style=0):
        ref = f"{chr(65 + col)}{number}"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(value if value is not None else ""))
        return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'
    sheet_rows = ['<row r="1" ht="24" customHeight="1">' + "".join(cell(i, 1, h, 1) for i, h in enumerate(headers)) + "</row>"]
    for index, row in enumerate(rows, 2):
        score_label = str(row.get("scoring_system_label") or "").strip()
        score_value = row["score"]
        score_display = f"{score_label} · {score_value}分" if score_label else score_value
        values = [index - 1, row["planet_name"], score_display, row["grade"], row["category"],
                  row["galaxy"], row["portal"], row.get("found_at", "")]
        sheet_rows.append(f'<row r="{index}">' + "".join(cell(i, index, value) for i, value in enumerate(values)) + "</row>")
    widths = [9, 32, 12, 12, 16, 10, 23, 24]
    sheet = f'''<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0">
    <pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>
    <sheetFormatPr defaultRowHeight="18"/><cols>''' + "".join(
        f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>' for i, width in enumerate(widths, 1)
    ) + '</cols><sheetData>' + "".join(sheet_rows) + f'</sheetData><autoFilter ref="A1:H{len(rows)+1}"/></worksheet>'
    files = {
        "[Content_Types].xml": '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>''',
        "_rels/.rels": '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>''',
        "xl/workbook.xml": f'''<workbook xmlns="{ns}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="星球档案" sheetId="1" r:id="rId1"/></sheets></workbook>''',
        "xl/_rels/workbook.xml.rels": '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>''',
        "xl/styles.xml": f'''<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF285F5C"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf fontId="0" fillId="0" borderId="0" xfId="0"/><xf fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs></styleSheet>''',
        "xl/worksheets/sheet1.xml": sheet,
    }
    files["xl/styles.xml"] = files["xl/styles.xml"].replace(
        "</styleSheet>",
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, text in files.items():
            archive.writestr(path, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + text)
    return output.getvalue()
