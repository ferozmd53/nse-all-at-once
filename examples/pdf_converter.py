
import os
import re
import json
import glob
import fitz  # PyMuPDF
import pytesseract
from PIL import Image
import io

# ============ CONFIG — edit these ============
PDF_FOLDER = r"C:\Users\soiku\Desktop\26"   # folder containing your 100 PDFs
CACHE_FOLDER = PDF_FOLDER   # where JSON caches get saved
TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
DPI = 200
QUERIES = ["azmi"]
#QUERIES = ["mohammad","moham", "abdul", "md","KHATO","KHATU","ANWAR","FEROZ","FIROZ","FIROJ","ALI","HAS","sajd"]   # names to search for
# ================================================

pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
os.makedirs(CACHE_FOLDER, exist_ok=True)

label_pattern = re.compile(r'(Fathers Name\s*:|Husbands Name\s*:|Mothers Name\s*:|Name\s*:)')


def ocr_pdf_to_json(pdf_path, cache_path):
    """OCR every page of a PDF and save {page_num: text} to a JSON cache file."""
    doc = fitz.open(pdf_path)
    page_texts = {}
    for i, page in enumerate(doc, start=1):
        pix = page.get_pixmap(dpi=DPI)
        img = Image.open(io.BytesIO(pix.tobytes("png")))
        text = pytesseract.image_to_string(img)
        page_texts[str(i)] = text
        print(f"    OCR page {i}/{len(doc)}")
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(page_texts, f)
    return page_texts


def get_polling_station_details(pages):
    page1_text = pages.get("1", "")
    m = re.search(r'3\. Polling station details.*?(?=4\. NUMBER OF ELECTORS)', page1_text, re.DOTALL)
    return m.group(0).strip() if m else "Polling station details not found."


def extract_records(text, page_num, lookahead=3):
    records = []
    lines = text.split('\n')
    n = len(lines)
    i = 0
    while i < n:
        line = lines[i]
        if re.search(r'(?<!Fathers )(?<!Husbands )(?<!Mothers )Name\s*:', line):
            parts = label_pattern.split(line)
            names = []
            for j in range(1, len(parts), 2):
                label = parts[j].strip()
                value = parts[j + 1].strip() if j + 1 < len(parts) else ''
                if label.startswith('Name'):
                    names.append(value)
            if names:
                relations = []
                for offset in range(1, lookahead + 1):
                    if i + offset >= n:
                        break
                    candidate = lines[i + offset]
                    if re.search(r'(Fathers Name|Husbands Name|Mothers Name)\s*:', candidate):
                        rparts = label_pattern.split(candidate)
                        for j in range(1, len(rparts), 2):
                            label = rparts[j].strip().rstrip(':')
                            value = rparts[j + 1].strip() if j + 1 < len(rparts) else ''
                            relations.append((label, value))
                        break
                for idx, nm in enumerate(names):
                    rel_label, rel_value = relations[idx] if idx < len(relations) else ('', '')
                    if len(nm) > 1:
                        records.append({
                            'page': page_num, 'name': nm,
                            'relation_label': rel_label, 'relation_name': rel_value
                        })
        i += 1
    return records


def matches(name, qs):
    nl = name.lower()
    return any(re.search(r'\b' + re.escape(q.lower()), nl) for q in qs)


def main():
    pdf_files = sorted(glob.glob(os.path.join(PDF_FOLDER, "*.pdf")))
    print(f"Found {len(pdf_files)} PDF file(s) in {PDF_FOLDER}\n")

    total_matches = 0

    for pdf_path in pdf_files:
        base = os.path.splitext(os.path.basename(pdf_path))[0]
        cache_path = os.path.join(CACHE_FOLDER, base + ".json")

        # Use cache if it already exists, otherwise OCR and save it
        if os.path.exists(cache_path):
            with open(cache_path, encoding="utf-8") as f:
                pages = json.load(f)
        else:
            print(f"OCR-ing: {base}.pdf ...")
            pages = ocr_pdf_to_json(pdf_path, cache_path)

        records = []
        for page_num, text in pages.items():
            records.extend(extract_records(text, int(page_num)))

        file_matches = [r for r in records if matches(r['name'], QUERIES)]
        if not file_matches:
            continue

        print("=" * 70)
        print(f"FILE: {base}.pdf")
        print("=" * 70)
        print(get_polling_station_details(pages))
        print("-" * 70)
        for r in file_matches:
            print(f"Page {r['page']:>2} | Name: {r['name']:<30} | {r['relation_label']}: {r['relation_name']}")
        print()
        total_matches += len(file_matches)

    print(f"\nGRAND TOTAL matches across all PDFs: {total_matches}")


if __name__ == "__main__":
    main()
