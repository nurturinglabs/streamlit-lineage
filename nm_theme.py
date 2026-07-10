import streamlit as st


NM_NAVY = "#003366"


def nm_inject_css():
    """Inject the minimal NM theme CSS required by pipeline_lineage.py."""
    st.markdown(
        """
        <style>
          @import url('https://fonts.googleapis.com/css2?family=Oswald:wght@400;600;700&display=swap');

          [data-testid="stHeader"],
          [data-testid="stToolbar"],
          [data-testid="stDecoration"],
          #MainMenu,
          footer {
            display: none;
          }

          .stApp {
            background: #F3F6FA;
          }

          .main .block-container {
            max-width: none;
            padding: 12px 28px 20px !important;
          }

          body {
            color: #0F1929;
            background: #F3F6FA;
          }

          div[data-testid="stMarkdownContainer"] > div {
            box-sizing: border-box;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )
