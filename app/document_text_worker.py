"""Bounded PDF text extraction in a disposable process. No network or API settings."""
import io
import json
import sys


def main():
    from pypdf import PdfReader,filters
    for name in ('MAX_DECLARED_STREAM_LENGTH','MAX_ARRAY_BASED_STREAM_OUTPUT_LENGTH','JBIG2_MAX_OUTPUT_LENGTH','LZW_MAX_OUTPUT_LENGTH','RUN_LENGTH_MAX_OUTPUT_LENGTH','ZLIB_MAX_OUTPUT_LENGTH','ZLIB_MAX_RECOVERY_INPUT_LENGTH'):
        setattr(filters,name,2_000_000)
    raw=sys.stdin.buffer.read(600001)
    if len(raw)>600000:raise ValueError('file_limit')
    reader=PdfReader(io.BytesIO(raw),strict=True)
    if reader.is_encrypted or len(reader.pages)>40:raise ValueError('page_or_encryption_limit')
    pages=[];total=0;characters=0
    for index,page in enumerate(reader.pages):
        content=page.get_contents()
        total+=len(content.get_data()) if content is not None else 0
        if total>5_000_000:raise ValueError('stream_limit')
        text=page.extract_text() or '';characters+=len(text)
        if characters>50000:raise ValueError('text_limit')
        pages.append({'page':index+1,'text':text})
    print(json.dumps({'pages':pages,'text':'\n'.join(p['text'] for p in pages)},ensure_ascii=True))


if __name__=='__main__':
    try:main()
    except Exception:
        print('{"error":"PDF text unavailable or limit exceeded"}')
        sys.exit(1)
