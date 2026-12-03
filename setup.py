from setuptools import setup, find_packages

setup(
    name="nselocaldb",
    version="0.1.0",
    author="YOUR_NAME",
    author_email="YOUR_EMAIL",
    description="Fast NSE historical local database downloader",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    url="https://github.com/YOUR_USERNAME/nse-local-db",
    packages=find_packages(),
    install_requires=[
        "aiohttp",
        "pandas",
        "duckdb",
        "requests",
        "curl_cffi",
        "pyarrow"
    ],
    python_requires=">=3.8",
)
