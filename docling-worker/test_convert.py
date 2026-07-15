from docling.document_converter import DocumentConverter

input_path = "downloaded_2104049_1.pdf"
output_path = "output.md"

converter = DocumentConverter()
result = converter.convert(input_path)

markdown_text = result.document.export_to_markdown()

with open(output_path, "w", encoding="utf-8") as f:
    f.write(markdown_text)

print(f"✅ Converted '{input_path}' to '{output_path}'")
print(f"📄 Markdown length: {len(markdown_text)} characters")
