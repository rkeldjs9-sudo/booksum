import streamlit as st
from PIL import Image
import easyocr
import requests
import json
from urllib.parse import quote
import numpy as np
import io
import re
import difflib

# ==========================================================
# 0. UI 설정 및 API 키 로딩
# ==========================================================
st.set_page_config(page_title="BookSum", layout="wide")

# CSS: 글꼴 크기 확대, 입력 필드 가로 폭 축소, 파일 업로더 세로 폭 확대 적용
st.markdown("""
<style>
#MainMenu {visibility: hidden;} 
footer {visibility: hidden;}
html, body, [class*="st-emotion-cache"] {
    font-size: 1.2rem;
}
/* 입력/업로드 위젯의 최대 폭을 설정하여 가로 길이 줄이기 */
.stFileUploader, .stTextInput {
    max-width: 600px; 
    margin-left: auto;
    margin-right: auto;
}
/* 파일 업로더 드롭존 높이 조정 */
.stFileUploader > div > label {
    min-height: 150px; 
    padding-top: 50px;
    padding-bottom: 50px;
}
/* 이미지 중앙 정렬을 위한 스타일 */
div.stImage > img {
    margin-left: auto;
    margin-right: auto;
    display: block;
}
/* 줄거리 텍스트 크기 강조 */
/* st.info 블록 내부의 텍스트 크기를 더 키워 눈에 잘 들어오게 함 */
div[data-testid="stInfo"] {
    font-size: 1.3rem;
    line-height: 1.6;
}
/* [추가] 줄거리 텍스트 블록의 최대 가로 폭을 800px로 제한하여 가독성 개선 */
/* st.info 컴포넌트 전체를 감싸는 컨테이너에 적용 */
section[data-testid="stSidebar"] + div > div > div:nth-child(4) div[data-testid="stVerticalBlock"] div[data-testid="stInfo"] {
    max-width: 800px; /* 줄거리 블록의 최대 폭을 설정 */
    margin: 0 auto; /* 중앙 정렬 */
}
</style>
""", unsafe_allow_html=True)

NAVER_CLIENT_ID = None
NAVER_CLIENT_SECRET = None
try:
    # Streamlit Secrets에서 API 키 로드
    NAVER_CLIENT_ID = st.secrets["naver_client_id"]
    NAVER_CLIENT_SECRET = st.secrets["naver_client_secret"]
except KeyError:
    if not st.session_state.get('key_error_shown', False):
        st.error("🚨 환경 설정 오류: '.streamlit/secrets.toml' 파일에서 네이버 API 키를 찾을 수 없습니다. 키를 확인해 주세요.")
        st.session_state.key_error_shown = True

NAVER_API_URL = "https://openapi.naver.com/v1/search/book.json"

# ==========================================================
# 1. Session State 초기화
# ==========================================================
if 'search_results' not in st.session_state:
    st.session_state.search_results = None 
if 'selected_book_index' not in st.session_state:
    st.session_state.selected_book_index = 0
if 'last_title_input' not in st.session_state:
    st.session_state.last_title_input = ""
if 'book_title_input_key' not in st.session_state:
    st.session_state.book_title_input_key = ""
if 'active_tab' not in st.session_state:
    st.session_state.active_tab = "list" 
if 'ocr_auto_search_flag' not in st.session_state:
    st.session_state.ocr_auto_search_flag = False

# ==========================================================
# 2. 핵심 함수 정의
# ==========================================================

@st.cache_resource(show_spinner="OCR 엔진 로딩 및 텍스트 인식 중...")
def ocr_image(image_file_bytes):
    if 'ocr_reader' not in st.session_state:
        st.session_state.ocr_reader = easyocr.Reader(['ko', 'en']) 
    
    reader = st.session_state.ocr_reader
    try:
        image = Image.open(io.BytesIO(image_file_bytes)).convert('RGB')
        img_array = np.array(image)
        
        # detail=0: 추출된 텍스트만 리스트로 반환
        result = reader.readtext(img_array, detail=0) 
        return " ".join(result) 
    except Exception as e:
        return ""

def get_best_matches(query, book_list):
    # HTML 태그 제거
    titles = [re.sub('<[^>]*>', '', book['title']) for book in book_list]
    # 쿼리 길이에 따라 매칭 임계값 조정
    cutoff_val = 0.6 if len(query) > 10 else 0.5 
    
    # 가장 유사한 제목 5개 찾기
    matches = difflib.get_close_matches(query, titles, n=5, cutoff=cutoff_val)
    
    matched_books = []
    for match_title in matches:
        for book in book_list:
            clean_book_title = re.sub('<[^>]*>', '', book['title'])
            if clean_book_title == match_title:
                matched_books.append(book)
                break
    return matched_books

@st.cache_data(show_spinner="네이버 책 정보 검색 중...")
def get_book_data_from_naver_api(query, ocr_text): 
    
    if not query.strip() or not NAVER_CLIENT_ID: 
        if NAVER_CLIENT_ID: st.error("검색어가 비어있습니다.")
        return []

    encoded_query = quote(query)
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET
    }
    # 최대 10개 검색, 유사도순 정렬
    request_url = f"{NAVER_API_URL}?query={encoded_query}&display=10&sort=sim"
    
    try:
        response = requests.get(request_url, headers=headers)
        status_code = response.status_code
        
        if status_code != 200:
            st.error(f"🔴 API 호출 실패! (HTTP {status_code})")
            return None

        data = response.json()
        
        if 'items' in data and data['items']:
            results = data['items']
            
            # OCR 텍스트가 5자 이상일 경우 OCR 텍스트로 유사도 매칭 시도
            match_query = ocr_text if len(ocr_text) > 5 else query
            matches = get_best_matches(match_query, results)
            
            # 유사도 매칭에 실패하면 원본 검색 결과 전체 사용
            if not matches and results: 
                matches = results 
                
            return matches
            
        else:
            return []
            
    except requests.exceptions.RequestException as e:
        st.error(f"🚨 네트워크 또는 요청 오류가 발생했습니다: {e}")
        return None

def preprocess_for_summary(text):
    # 1. HTML 태그 제거
    text = re.sub('<[^>]*>', '', text)
    # 2. 줄임표(..)를 마침표와 공백(. )으로 통일
    text = re.sub(r'\s*\.{2,}\s*', '. ', text)
    # 3. 다중 공백 제거 및 양쪽 공백 제거
    text = re.sub(r'\s+', ' ', text).strip()
    
    # 광고/홍보성 키워드 리스트
    promo_keywords = [
        "베스트셀러", "재출간", "수상", "판매", "출간", "서점대상", "아마존",
        "특별부록", "단편 외전", "올타임 스테디셀러", "표지", "강렬하고 새로운",
        "국내 종이책 기준", "기록한", "절판기간", "매료시킨", "성취", "아우르는",
        "사랑을 받아왔다", "전연령대 독자의", "전연령대", "청소년부터 성인",
        "화제의", "필독서", "흥행", "감동", "이 시대", "출판사", "독자", "추천",
        "서평", "리뷰", "작가", "전 세계", "찬사", "감동적인", "소개", "기념"
    ]
    
    # 마침표, 물음표, 느낌표, 줄 바꿈을 기준으로 문장 분리
    sentences = re.split(r'([.!?\n])\s*', text) 
    
    filtered_sentences = []
    current_sentence = ""
    for item in sentences:
        if re.match(r'[.!?\n]', item.strip()):
            if current_sentence:
                current_sentence_strip = current_sentence.strip()
                
                # 문장이 20자보다 길고 (너무 짧은 문장 필터링), 광고 키워드를 포함하지 않으면 추가
                if len(current_sentence_strip) > 20 and not any(keyword in current_sentence_strip for keyword in promo_keywords):
                    filtered_sentences.append(current_sentence_strip)
                current_sentence = ""
            filtered_sentences.append(item.strip())
        else:
            current_sentence += item

    # 필터링된 문장들을 다시 공백으로 연결하여 반환
    return " ".join(filtered_sentences).strip()

# ==========================================================
# 3. SIDEBAR 제거
# ==========================================================
# 사이드바 제거됨

# ==========================================================
# 4. MAIN AREA : 결과 표시 (중앙 정렬 및 동적 표시 개선 적용)
# ==========================================================

st.markdown(f"<h1 style='text-align: center;'>📚 BookSum</h1>", unsafe_allow_html=True)
st.markdown("---")


# --- A. 검색 전 (입력/안내) 상태 ---
if st.session_state.search_results is None or len(st.session_state.search_results) == 0:
    
    col_spacer_l, col_center, col_spacer_r = st.columns([1, 4, 1])
    
    with col_center:
        
        st.markdown(f"<h3 style='text-align: center; margin-top: 15px;'>책 제목 또는 사진을 입력해주세요</h3>", unsafe_allow_html=True)
        
        col_narrow_l, col_narrow_center, col_narrow_r = st.columns([1, 3, 1])
        
        with col_narrow_center:
            uploaded_file_main = st.file_uploader("책 표지 이미지 업로드", type=['png', 'jpg', 'jpeg'], key="main_uploader", label_visibility="collapsed")
            
            ocr_text_from_main = ""
            
            # --- [ OCR 실행 및 자동 검색 로직 ] ---
            if uploaded_file_main is not None:
                # 파일이 업로드되었을 때 OCR 실행 및 텍스트 추출
                uploaded_file_main.seek(0)
                uploaded_file_bytes = uploaded_file_main.read()
                
                with st.spinner('이미지 분석 중...'):
                    ocr_text_from_main = ocr_image(uploaded_file_bytes)
                
                if ocr_text_from_main:
                    st.success(f"✅ OCR 추출 완료! (추출 제목: {ocr_text_from_main[:20]}...)")
                    
                    # *** 여기서 OCR 텍스트 기반으로 자동 검색 실행 ***
                    if not st.session_state.search_results:
                        st.toast("OCR 텍스트로 자동 검색을 시작합니다.", icon='🔍')
                        # 검색 실행 및 상태 저장
                        st.session_state.search_results = get_book_data_from_naver_api(ocr_text_from_main, ocr_text_from_main) 
                        st.session_state.last_title_input = ocr_text_from_main
                        st.session_state.selected_book_index = 0
                        st.session_state.active_tab = "list" 
                        st.rerun() # 검색 결과 표시를 위해 화면 새로 고침
                else:
                    st.warning("OCR에서 텍스트를 추출하지 못했습니다.")
            # --- [ OCR 실행 및 자동 검색 로직 끝 ] ---
            
            # 텍스트 입력 필드는 OCR 결과 또는 마지막 입력값으로 채워짐
            book_title_input = st.text_input(
                "검색할 책 제목을 입력하세요.", 
                value=ocr_text_from_main if ocr_text_from_main else st.session_state.last_title_input,
                placeholder="예: 아몬드",
                key="book_title_input_key",
                label_visibility="collapsed"
            )
            
            if st.button("🚀 책 정보 검색 시작", use_container_width=True, type="primary", key="main_search_btn"):
                if book_title_input:
                    # 버튼 클릭 시 검색 실행
                    st.session_state.search_results = get_book_data_from_naver_api(book_title_input, ocr_text_from_main) 
                    st.session_state.last_title_input = book_title_input
                    st.session_state.selected_book_index = 0
                    st.session_state.active_tab = "list" 
                    st.rerun() 
                else:
                    st.error("검색할 책 제목을 입력해주세요.")


# --- B. 검색 후 (결과 목록) 상태 ---
elif st.session_state.search_results and len(st.session_state.search_results) > 0:
    
    matches = st.session_state.search_results
    
    detail_tab_title = "책 정보 보기"
    list_tab_title = "📊 검색 결과 목록"
    
    # 현재 활성화된 탭에 따라 탭 순서를 동적으로 변경
    if st.session_state.active_tab == "detail":
        tab_titles = [detail_tab_title, list_tab_title]
        tab_detail, tab_list = st.tabs(tab_titles)
    else:
        tab_titles = [list_tab_title, detail_tab_title]
        tab_list, tab_detail = st.tabs(tab_titles)

    
    # --- [ Tab 1: 검색 결과 목록 (카드 뷰) ] ---
    with tab_list:
        if st.session_state.active_tab == "detail":
            st.session_state.active_tab = "list" 
            
        st.subheader(f"'{st.session_state.last_title_input}' 검색 결과 ({len(matches)}건)")
        
        cols = st.columns(3) 
        
        for i, book in enumerate(matches):
            col = cols[i % 3]
            
            clean_title = re.sub('<[^>]*>', '', book['title'])
            clean_author = re.sub('<[^>]*>', '', book['author'])
            
            is_selected = st.session_state.selected_book_index == i

            with col:
                st.markdown(
                    f"""
                    <div style="
                        border: 2px solid {'#1f77b4' if is_selected else '#ddd'}; 
                        padding: 10px; 
                        border-radius: 8px; 
                        height: 380px;
                        display: flex;
                        flex-direction: column;
                        justify-content: space-between;
                        align-items: center;
                        background-color: {'#e6f7ff' if is_selected else '#ffffff'};
                        box-shadow: 2px 2px 5px rgba(0,0,0,0.1);
                        transition: all 0.3s;
                    "
                    >
                        <img src="{book.get('image', 'https://via.placeholder.com/100x150?text=No+Image')}" style="max-height: 150px; object-fit: contain; margin-bottom: 10px;"/>
                        <div style="text-align: center; flex-grow: 1; overflow: hidden; width: 100%;">
                            <p style="font-weight: bold; margin-bottom: 5px; height: 3em; line-height: 1.5; overflow: hidden;">{clean_title}</p>
                            <p style="font-size: 0.9em; color: #555;">{clean_author} | {book.get('publisher')}</p>
                        </div>
                    </div>
                    """, 
                    unsafe_allow_html=True
                )
                
                if st.button(f"선택 및 요약 보기", key=f"select_btn_{i}", use_container_width=True):
                    st.session_state.selected_book_index = i
                    st.session_state.active_tab = "detail" 
                    st.toast(f"'{clean_title}' 선택 완료! 상세 탭으로 전환합니다.", icon='✔️')
                    st.rerun() 

    # --- [ Tab 2: 상세 요약 및 전처리 ] ---
    with tab_detail:
        if st.session_state.selected_book_index is not None:
            selected_book_data = matches[st.session_state.selected_book_index]
            
            clean_title = re.sub('<[^>]*>', '', selected_book_data['title'])
            
            st.header(f"📘 {clean_title}")
            st.markdown("---")
            
            # 메타데이터 영역: 중앙 정렬
            col_meta_l, col_meta_center, col_meta_r = st.columns([1.5, 2, 1.5])
            
            with col_meta_center:
                st.image(selected_book_data.get('image', 'https://via.placeholder.com/100x150?text=No+Image'), width=200)
                st.markdown("---")
                
                st.markdown(f"<p style='text-align: center; margin-bottom: 2px;'><b>저자:</b> <b>{re.sub('<[^>]*>', '', selected_book_data.get('author', '저자 미상'))}</b></p>", unsafe_allow_html=True)
                st.markdown(f"<p style='text-align: center; margin-bottom: 2px;'><b>출판사:</b> {selected_book_data.get('publisher', '정보 없음')}</p>", unsafe_allow_html=True)
                st.markdown(f"<p style='text-align: center; margin-bottom: 2px;'><b>출간일:</b> {selected_book_data.get('pubdate', '정보 없음')}</p>", unsafe_allow_html=True)
                st.markdown(f"<p style='text-align: center; margin-bottom: 2px;'><b>ISBN:</b> {selected_book_data.get('isbn', '정보 없음')}</p>", unsafe_allow_html=True)
                
                # *** 클릭 가능한 네이버 책 바로가기 링크 ***
                st.markdown(f"""
                    <p style='text-align: center; margin-bottom: 20px;'>
                        <a href="{selected_book_data.get('link')}" target="_blank">
                            [네이버 책 바로가기]
                        </a>
                    </p>
                    """, unsafe_allow_html=True)
            
            st.markdown("---") 
            
            # [수정] 줄거리 영역: 중앙 정렬된 좁은 가로 폭으로 표시
            col_summary_l, col_summary_center, col_summary_r = st.columns([1, 4, 1])

            with col_summary_center:
                description_text = selected_book_data.get('description', '')
                clean_description = re.sub('<[^>]*>', '', description_text).strip()
                
                if not clean_description or len(clean_description) < 50:
                    st.warning("⚠️ API에서 충분한 줄거리(Synopsis)를 찾지 못했습니다. (네이버 API 한계)")
                    
                    with st.expander("추가 정보 보기", expanded=False):
                        st.text_area("원본", value=clean_description if clean_description else "줄거리 내용 없음", height=150, label_visibility="collapsed")
                else:
                    processed_summary = preprocess_for_summary(clean_description)
                    
                    # [수정] 중앙 정렬된 컬럼 안에서 제목도 중앙 정렬
                    st.markdown("<h3 style='text-align: center;'>줄거리</h3>", unsafe_allow_html=True)
                    
                    if processed_summary:
                        # CSS로 max-width: 800px 및 margin: 0 auto 설정되어 가로 폭이 제한됨
                        st.info(processed_summary, icon="✂️") 
                    else:
                        st.error("전처리 결과, 줄거리가 너무 짧거나 모두 필터링되었습니다.")
                    
                    st.markdown("---")
                    
                    with st.expander("추가 정보 보기", expanded=False):
                        st.text_area("원본", value=clean_description, height=200, label_visibility="collapsed")

        else:
            st.info("탭에서 책을 선택해 주세요.")

# ==========================================================
# 5. FOOTER : 홈 버튼 배치 (최하단)
# ==========================================================
st.markdown("---")

home_col_l, home_col_center, home_col_r = st.columns([2, 1, 2])

with home_col_center:
    if st.button("🏠 홈으로 돌아가기 (검색 초기화)", use_container_width=True, type="secondary", key="footer_home_btn"):
        st.session_state.search_results = None
        st.session_state.last_title_input = ""
        st.session_state.book_title_input_key = ""
        st.session_state.selected_book_index = 0
        st.session_state.active_tab = "list" 
        st.rerun()