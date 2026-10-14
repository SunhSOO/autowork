import io
import math
import unicodedata
from datetime import date,timedelta
from openpyxl import Workbook
from openpyxl.styles import Font,PatternFill,Alignment,Border,Side
from openpyxl.worksheet.pagebreak import Break
from .reports import LABELS

def visual_width(s): return sum(2 if unicodedata.east_asian_width(x) in 'WF' else 1 for x in str(s))
def export_workbook(summary):
    wb=Workbook(); wb.remove(wb.active)
    navy='172C43'; gray='EDF1F5'; line='DCE3EB'
    sources=summary['sources']; target_ids={x['id'] for x in summary['targets']}; supplied={x['user_id'] for x in sources}
    missing=[x['name'] for x in summary['targets'] if x['id'] not in supplied]
    def sheet(title,headers,widths):
        sh=wb.create_sheet(title); n=len(headers)
        sh.sheet_view.showGridLines=False
        sh.merge_cells(start_row=1,start_column=1,end_row=1,end_column=n)
        sh.cell(1,1,'프로젝트 주간업무보고' if title=='종합 주간보고' else title)
        sh.cell(1,1).font=Font(name='맑은 고딕',size=18,bold=True,color=navy); sh.row_dimensions[1].height=36
        end=(date.fromisoformat(summary['week'])+timedelta(days=4)).isoformat()
        meta=[f"{summary['project_snapshot']['name']}  |  {summary['week']} ~ {end}",f"{summary['project_snapshot'].get('department','')}  ·  담당 {summary['project_snapshot'].get('owner_name','')}  ·  {'확정' if summary['state']=='final' else '초안'} v{summary['number']}",f"제출 {len(supplied & target_ids)}/{len(target_ids)}명  ·  미포함: {', '.join(missing) or '없음'}"]
        for row,val in enumerate(meta,2):
            sh.merge_cells(start_row=row,start_column=1,end_row=row,end_column=n); sh.cell(row,1,val); sh.cell(row,1).data_type='s'; sh.cell(row,1).font=Font(name='맑은 고딕',size=10,color=navy); sh.cell(row,1).alignment=Alignment(wrap_text=True,vertical='top'); sh.row_dimensions[row].height=30
        for col,(h,w) in enumerate(zip(headers,widths),1):
            sh.cell(6,col,h).font=Font(name='맑은 고딕',bold=True,color='FFFFFF',size=10)
            sh.cell(6,col).fill=PatternFill('solid',fgColor=navy)
            sh.column_dimensions[sh.cell(6,col).column_letter].width=w
        sh.row_dimensions[6].height=26; sh.freeze_panes='B7'; sh.print_title_rows='1:6'
        sh.sheet_properties.pageSetUpPr.fitToPage=True
        sh.page_setup.orientation='landscape'; sh.page_setup.paperSize=sh.PAPERSIZE_A4; sh.page_setup.fitToWidth=1; sh.page_setup.fitToHeight=0
        sh.page_margins.left=.3; sh.page_margins.right=.3; sh.oddFooter.center.text='&P / &N'
        return sh
    def add(sh,values,issue=False):
        row=sh.max_row+1; height=24
        for col,v in enumerate(values,1):
            cell=sh.cell(row,col,str(v)); cell.data_type='s'
            cell.font=Font(name='맑은 고딕',size=10,color=navy)
            cell.alignment=Alignment(vertical='top',wrap_text=True)
            cell.border=Border(bottom=Side(style='hair',color=line))
            cell.fill=PatternFill('solid',fgColor='FFF2E1' if issue else (gray if col==1 else 'FFFFFF'))
            width=max(10,sh.column_dimensions[cell.column_letter].width-2)
            count=sum(max(1,math.ceil(visual_width(part)/width)) for part in str(v).split('\n'))
            height=max(height,count*15+10)
        sh.row_dimensions[row].height=min(390,height)
    def item_chunks(item):
        lines=['• '+item['title']]+['    - '+d for d in item['details']]
        # Split exceptionally long lines into literal continuation rows before Excel's row-height limit.
        expanded=[]
        for s in lines:
            while len(s)>180:
                expanded.append(s[:180]); s='      '+s[180:]
            expanded.append(s)
        return ['\n'.join(expanded[i:i+6]) for i in range(0,len(expanded),6)]
    sh=sheet('종합 주간보고',['구분','업무 내용','담당자'],[22,94,22])
    for label,section in zip(LABELS,summary['sections']):
        if not section['items']: add(sh,[label,'해당 없음' if section['none'] else '미작성',''],label=='이슈사항')
        for item in section['items']:
            for ix,chunk in enumerate(item_chunks(item)): add(sh,[label if ix==0 else '계속',chunk,item.get('author','')],label=='이슈사항')
    sh=sheet('직원별 상세',['작성자','구분','제출 내용'],[20,24,94])
    for source in sources:
        for label,section in zip(LABELS,source['sections']):
            if not section['items']: add(sh,[source['name'],label,'해당 없음' if section['none'] else '미작성'])
            for item in section['items']:
                for chunk in item_chunks(item): add(sh,[source['name'],label,chunk],label=='이슈사항')
    sh=sheet('이슈사항',['구분','작성자','이슈 및 영향과 지원 요청'],[22,22,94])
    for source in sources:
        for item in source['sections'][4]['items']:
            for chunk in item_chunks(item): add(sh,['직원 제출 원문',source['name'],chunk],True)
    for item in summary['sections'][4]['items']:
        for chunk in item_chunks(item): add(sh,['관리자 종합',item.get('author',''),chunk],True)
    if sh.max_row==6: add(sh,['이슈사항','','제출된 이슈 없음'])
    for sh in wb: sh.print_area=sh.dimensions
    out=io.BytesIO(); wb.save(out); return out.getvalue()
