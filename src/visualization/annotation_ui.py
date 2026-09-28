from datetime import date
import streamlit as st
from src.data.chart_annotations import ChartAnnotations


def render_annotation_editor(symbol: str, store: ChartAnnotations) -> None:
    drawings = store.list(symbol)
    with st.popover(f'管理辅助线 · {len(drawings)}'):
        if not drawings:
            st.caption('在图上选择水平线或趋势线，点击绘制后自动保存。')
            return
        by_id = {d['id']: d for d in drawings}
        selected = st.selectbox('选择辅助线', list(by_id), format_func=lambda i: ('★ ' if by_id[i]['important'] else '') + by_id[i]['label'], key='drawing_select_' + symbol)
        drawing = dict(by_id[selected])
        with st.form('drawing_edit_' + symbol + selected):
            drawing['label'] = st.text_input('名称', drawing['label'], max_chars=80)
            drawing['important'] = st.checkbox('重要辅助线', drawing['important'])
            drawing['color'] = st.color_picker('颜色', drawing['color'])
            if drawing['kind'] == 'horizontal':
                drawing['price'] = st.number_input('价格', min_value=0.000001, value=float(drawing['price']), format='%.4f')
            else:
                points = []
                for i, point in enumerate(drawing['points']):
                    points.append({'time': st.date_input(f'端点 {i+1} 日期', date.fromisoformat(point['time'])).isoformat(),
                                   'value': st.number_input(f'端点 {i+1} 价格', min_value=0.000001, value=float(point['value']), format='%.4f')})
                drawing['points'] = points
            save, remove = st.columns(2)
            if save.form_submit_button('保存修改'):
                try:
                    store.upsert(symbol, drawing)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.rerun()
            if remove.form_submit_button('删除辅助线'):
                store.delete(symbol, [selected])
                st.rerun()
