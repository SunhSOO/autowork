"""Shared print layout adapted from the supplied Gailab workbook style spec."""
import io
import math
import re
import unicodedata
from datetime import date, timedelta
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from .reports import LABELS

# 통합 현황(status_report)과 같은 색을 쓴다.
INK='172B45'; GROUND='F4F6FA'; RULE='D7DEE8'; GRAY='5B6675'; MUTED='9AA3AF'; WHITE='FFFFFF'
GREEN='16876F'; GREEN_LIGHT='E3F3EE'; BLUE='3A5FC6'
BAND_COLORS=dict(zip(LABELS,['16876F','C17A00','3A5FC6','6F52A8','C24848']))      # 완료·진행·계획·기타·이슈
STATES={'empty':'미작성','draft':'작성 중','changes':'수정 요청','submitted':'제출 완료'}
RULE_B=Border(bottom=Side(style='thin',color=RULE))
SECTION_B=Border(bottom=Side(style='medium',color=INK))
RED_B=Border(bottom=Side(style='medium',color=INK))

def visual_width(value):
    return sum(1.75 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in str(value))

def line_count(value,width):
    return sum(max(1,math.ceil(visual_width(line)/max(1,width-3))) for line in str(value or '').split('\n'))

def put(ws,row,col,value='',size=10,bold=False,color=INK,fill=None,border=None,indent=0):
    cell=ws.cell(row,col,value)
    if isinstance(value,str): cell.data_type='s'
    cell.font=Font(name='맑은 고딕',size=size,bold=bold,color=color)
    cell.alignment=Alignment(horizontal='right' if isinstance(value,(int,float)) else 'left',vertical='top',wrap_text=True,indent=indent)
    if fill: cell.fill=PatternFill('solid',fgColor=fill)
    if border: cell.border=border
    return cell

def workbook():
    wb=Workbook(); wb.remove(wb.active)
    wb.properties.creator='지아이랩'; wb.properties.title='지아이랩 주간보고'
    return wb

class Sheet:
    def __init__(self,wb,name,title,week,widths=(6,38,80,24),meta='',period_span=1):
        self.ws=wb.create_sheet(name); self.widths=widths; self.n=len(widths); self.row=0
        ws=self.ws
        for i,width in enumerate(widths,1): ws.column_dimensions[get_column_letter(i)].width=width
        ws.sheet_view.showGridLines=False; ws.sheet_view.zoomScale=90
        ws.sheet_view.view='normal'; ws.sheet_view.zoomScaleNormal=90
        ws.sheet_properties.pageSetUpPr.autoPageBreaks=False
        ws.print_options.horizontalCentered=True
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.orientation='landscape'; ws.page_setup.paperSize=ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth=1; ws.page_setup.fitToHeight=0
        ws.page_margins.left=.25; ws.page_margins.right=.25
        ws.page_margins.top=.35; ws.page_margins.bottom=.5
        ws.page_margins.header=.12; ws.page_margins.footer=.15
        ws.oddFooter.left.text='지아이랩 주간보고'; ws.oddFooter.center.text='&P / &N'
        last=self.n-period_span
        self.next(42); self.span(1,last,title,size=20,bold=True)
        end=(date.fromisoformat(week)+timedelta(days=6)).isoformat()
        self.span(last+1,self.n,f'{week} ~ {end}',size=11,bold=True)
        self.next(6)
        for col in range(1,self.n+1): put(ws,self.row,col,border=RED_B)
        if meta: self.text(meta)
        self.space()

    def next(self,height=24):
        self.row+=1; self.ws.row_dimensions[self.row].height=height
        return self.row

    def span(self,start,end,value,**style):
        put(self.ws,self.row,start,value,**style)
        if end>start: self.ws.merge_cells(start_row=self.row,start_column=start,end_row=self.row,end_column=end)

    def space(self,height=12): self.next(height)

    def text(self,value,size=10,color=GRAY):
        self.next(max(22,line_count(value,sum(self.widths))*14.5+12))
        self.span(1,self.n,value,size=size,color=color)

    def section(self,label):
        self.next(max(28,line_count(label,sum(self.widths))*14.5+12))
        for col in range(1,self.n+1): put(self.ws,self.row,col,border=SECTION_B)
        self.span(1,self.n,label,size=12,bold=True,border=SECTION_B); self.space(8)

    def project_heading(self,label):
        self.space(20)
        self.next(max(60,line_count(label,sum(self.widths)*10/22)*28+24))
        border=Border(top=Side(style='medium',color=INK),bottom=Side(style='thin',color=RULE))
        self.span(1,self.n,label,size=22,bold=True,fill=GROUND,border=border)
        self.ws.cell(self.row,1).alignment=Alignment(horizontal='center',vertical='center',wrap_text=True)
        self.space(12)

    def header(self,labels,freeze_col='C'):
        self.next(26)
        for i,label in enumerate(labels,1): put(self.ws,self.row,i,label,bold=True,color=WHITE,fill=INK,indent=1)
        # Repeat the table header only when printing; keep the screen continuous.
        if not self.ws.print_title_rows:
            self.ws.print_title_rows=f'{self.row}:{self.row}'
        return self.row

    def record(self,values,bold_cols=(),muted_cols=(),minimum=26):
        h=max([minimum]+[line_count(v,w)*14.5+12 for v,w in zip(values,self.widths)])
        self.next(min(360,h))
        for col,value in enumerate(values,1):
            put(self.ws,self.row,col,value,bold=col in bold_cols,color=MUTED if col in muted_cols else INK,border=RULE_B,indent=1 if col==1 else 0)

    def band(self,label,count):
        self.next(26)
        for col in range(1,self.n+1): put(self.ws,self.row,col,fill=GROUND,border=RULE_B)
        self.span(1,self.n-1,label,size=11,bold=True,color=BAND_COLORS.get(label,INK),fill=GROUND,border=RULE_B,indent=1)
        put(self.ws,self.row,self.n,f'{count}건',size=9,color=GRAY,fill=GROUND,border=RULE_B)

    def finish(self): self.ws.print_area=f'A1:{get_column_letter(self.n)}{self.row}'

def task_chunks(details,width=80):
    """Split only above a printable row height, preserving all long paragraphs."""
    lines=[]
    for detail in details:
        for i,line in enumerate(detail.split('\n')): lines.append(('– ' if i==0 else '  ')+line)
    if not lines: return ['']
    if sum(line_count(line,width) for line in lines)<=22 and sum(map(len,lines))<30000:
        return ['\n'.join(lines)]
    wrapped=[]
    for line in lines:
        while visual_width(line)>width-4:
            used=0; cut=0
            for ch in line:
                used+=visual_width(ch)
                if used>width-4: break
                cut+=1
            space=line.rfind(' ',0,cut+1)
            if space>cut//2: cut=space+1
            wrapped.append(line[:cut]); line=line[cut:]
        wrapped.append(line)
    return ['\n'.join(wrapped[i:i+22]) for i in range(0,len(wrapped),22)]

def item_details(item):
    details=list(item.get('details',[]))
    if item.get('dates'): details.append('업무 날짜: '+', '.join(item['dates']))
    if item.get('collaborators'): details.append('협업 인원: '+', '.join(p['name'] for p in item['collaborators']))
    return details

def tasks(sheet,sections,with_author=False):
    sheet.header(['No','업무 항목','세부 내용','담당자' if with_author else '비고'])
    for label,section in zip(LABELS,sections):
        sheet.band(label,len(section['items']))
        if not section['items']: sheet.record(['—','해당 없음' if section['none'] else '미작성','',''],muted_cols=(1,2))
        for index,item in enumerate(section['items'],1):
            for part,chunk in enumerate(task_chunks(item_details(item))):
                title=item['title'] if part==0 else f"{item['title']} (계속 {part+1})"
                sheet.record([f'{index:02d}' if part==0 else '계속',title,chunk,item.get('author','') if with_author else ''],bold_cols=(2,),muted_cols=(1,))

def source_info(sheet,source):
    spans=[(1,2),(3,3),(4,4)]
    pairs=[
        [('작성자',f"{source['name']} · {source.get('username','')}"),('프로젝트',source.get('project_name','')),('제출 시각',(source.get('submitted') or '—').replace('T',' ')[:19])],
        [('소속 · 직급 · 직책',' · '.join(source.get(k) or '미지정' for k in ('team','rank','position'))),('보고 기간',sheet.ws.cell(1,4).value or ''),('제출 현황',STATES.get(source.get('state','submitted'),'미제출'))]
    ]
    for group in pairs:
        sheet.next(18)
        for (a,b),(label,_) in zip(spans,group): sheet.span(a,b,label,size=9,color=GRAY)
        h=max(26,max(line_count(value,sum(sheet.widths[a-1:b])) for (a,b),(_,value) in zip(spans,group))*14.5+12)
        sheet.next(h)
        for (a,b),(_,value) in zip(spans,group): sheet.span(a,b,value,bold=True,border=RULE_B)
    sheet.space()

def dashboard(wb,week,sections,meta):
    s=Sheet(wb,'요약 대시보드','주간 업무 요약',week,(36,9,9,9,9,9,9,9,13),meta,period_span=3)
    counts=[sum(len(group[i]['items']) for group in sections) for i in range(5)]
    s.section('업무 현황')
    cards=[('전체 업무',sum(counts)),('이번 주 완료',counts[0]),('진행 중',counts[1]),('다음 주 계획',counts[2]),('이슈',counts[4])]
    spans=[(1,1),(2,3),(4,5),(6,7),(8,9)]
    for height,is_value in [(22,False),(40,True)]:
        s.next(height)
        for i,((a,b),(label,value)) in enumerate(zip(spans,cards)):
            for col in range(a,b+1): put(s.ws,s.row,col,fill=GROUND)
            s.span(a,b,value if is_value else label,size=24 if is_value else 9,bold=True,color=GREEN if is_value and i==1 else INK if is_value else GRAY,fill=GROUND,indent=1)
    s.space(16); s.section('구분별 업무 건수')
    for i,(label,count) in enumerate(zip(LABELS,counts),2): put(s.ws,i,11,label); put(s.ws,i,12,count)
    s.ws.column_dimensions['K'].hidden=True; s.ws.column_dimensions['L'].hidden=True
    chart=BarChart(); chart.type='bar'; chart.style=2; chart.legend=None
    chart.add_data(Reference(s.ws,min_col=12,min_row=2,max_row=6))
    chart.set_categories(Reference(s.ws,min_col=11,min_row=2,max_row=6))
    chart.series[0].graphicalProperties.solidFill=INK; chart.series[0].graphicalProperties.line.noFill=True
    chart.visible_cells_only=False
    chart.y_axis.majorGridlines=None; chart.x_axis.majorGridlines=None
    chart.x_axis.delete=False; chart.y_axis.delete=False; chart.x_axis.scaling.orientation='maxMin'
    chart.dataLabels=DataLabelList(showVal=True,showCatName=False,showSerName=False,
                                   showLegendKey=False,showPercent=False,showBubbleSize=False,dLblPos='outEnd')
    chart.roundedCorners=False
    chart.graphical_properties=GraphicalProperties(solidFill=WHITE)
    chart.graphical_properties.line.noFill=True
    chart.gapWidth=60; chart.width=24; chart.height=6
    s.ws.add_chart(chart,f'A{s.row+1}')
    for _ in range(10): s.next(20)
    s.space()
    s.text('※ 전체 업무는 기타 업무를 포함한 다섯 구분의 업무 건수 합계입니다.',size=9)
    s.text('※ 보고에 기록된 업무만 집계합니다. 업무별 수행 날짜는 추정하지 않습니다.',size=9)
    s.finish()

def submission_sheet(wb,week,targets,meta):
    s=Sheet(wb,'제출 현황','지아이랩 주간보고 제출 현황',week,(14,12,10,10,42,14,22),meta,period_span=2)
    header=s.header(['팀','이름','직급','직책','프로젝트','상태','제출 시각'],freeze_col='A')
    for target in targets:
        state=target.get('state','empty'); submitted=state=='submitted'
        s.record([target.get('team') or '미지정',target['name'],target.get('rank') or '미지정',target.get('position') or '미지정',target.get('project_name',''),STATES.get(state,'미제출'),(target.get('submitted') or '').replace('T',' ')[:19]],bold_cols=(2,),minimum=28)
        put(s.ws,s.row,6,STATES.get(state,'미제출'),size=9,bold=True,color=GREEN if submitted else GRAY,fill=GREEN_LIGHT if submitted else GROUND,border=RULE_B,indent=1)
    if not targets: s.record(['','','','','보고 대상자가 없습니다.','',''])
    s.ws.auto_filter.ref=f'A{header}:G{s.row}'; s.finish()

def safe_sheet_name(uid,username):
    account=re.sub(r'[\\/*?:\[\]]','_',username)
    return f'개별_{uid}_{account}'[:31]

def named_sheet(wb,prefix,label):
    clean=re.sub(r'[\\/*?:\[\]\x00-\x1f]','_',label).strip()
    base=f'{prefix}_{clean or "이름 없음"}'
    used={name.casefold() for name in wb.sheetnames}
    name=base[:31].rstrip("'"); number=2
    while name.casefold() in used:
        suffix=f'_{number}'
        name=base[:31-len(suffix)].rstrip("'")+suffix; number+=1
    return name

def save_workbook(wb):
    out=io.BytesIO(); wb.save(out); return out.getvalue()
