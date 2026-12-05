"""JETIA Clinical Note Explorer — local Streamlit entry point."""

import streamlit as st

st.set_page_config(page_title="JETIA Clinical Note Explorer", layout="wide")

from jetia.config import load_config
from jetia.ui import main

main(load_config())
