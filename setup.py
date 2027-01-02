from setuptools import setup, find_packages

setup(
    name="nselocaldb",
    version="0.1.0",
    author="Feroz",
    description="NSE historical, intraday and live market data with SQLite caching and indicators",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    url="https://github.com/ferozmd53/nse-all-at-once",
    packages=find_packages(),
    install_requires=[
        "aiohttp",
        "curl_cffi",
        "numpy",
        "pandas",
        "requests",
    ],
    python_requires=">=3.9",
    extras_require={
        "shoonya": ["NorenRestApiPy", "xlwings"],
    },
)
