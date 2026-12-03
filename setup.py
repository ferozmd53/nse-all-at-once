from setuptools import setup, find_packages

setup(
    name="nselocaldb",
    version="0.1.1",
    author="Feroz MD",
    author_email="",
    description="Fast NSE historical local database downloader",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    url="https://github.com/ferozmd53/nse-all-at-once",
    packages=find_packages(),
    install_requires=[
        "aiohttp",
        "pandas",
        "duckdb",
        "requests",
        "pyarrow"
    ],
    python_requires=">=3.8",
)
