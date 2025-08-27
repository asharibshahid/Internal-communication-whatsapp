from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from .storage import STORAGE_PATHS
from datetime import datetime



def make_report_pdf(name, summary_text, image_notes, pdf_notes, out_path):
	doc = SimpleDocTemplate(str(out_path))
	styles = getSampleStyleSheet()
	story = []
	story.append(Paragraph(f"<b>Report — {name}</b>", styles['h1']))
	story.append(Paragraph(f"<i>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>", styles['h3']))
	story.append(Spacer(1, 0.2 * inch))
	story.append(Paragraph("<b>Executive Summary:</b>", styles['h2']))
	story.append(Paragraph(summary_text, styles['Normal']))
	story.append(Spacer(1, 0.2 * inch))
	if image_notes:
		story.append(Paragraph("<b>Image Analysis:</b>", styles['h2']))
		for note in image_notes:
			story.append(Paragraph(note, styles['Normal']))
		story.append(Spacer(1, 0.2 * inch))
	if pdf_notes:
		story.append(Paragraph("<b>PDF Analysis:</b>", styles['h2']))
		for note in pdf_notes:
			story.append(Paragraph(note, styles['Normal']))
		story.append(Spacer(1, 0.2 * inch))
	story.append(Paragraph("— RollingStones Bot", styles['Normal']))
	try:
		doc.build(story)
		return out_path
	except Exception:
		return None

def make_report_pdf_all(summary_per_employee, out_path):
	doc = SimpleDocTemplate(str(out_path))
	styles = getSampleStyleSheet()
	story = []
	story.append(Paragraph("<b>Combined Employee Report</b>", styles['h1']))
	story.append(Paragraph(f"<i>{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</i>", styles['h3']))
	story.append(Spacer(1, 0.2 * inch))
	for name, summary in summary_per_employee.items():
		story.append(Paragraph(f"<b>Report for {name}:</b>", styles['h2']))
		story.append(Paragraph(summary, styles['Normal']))
		story.append(Spacer(1, 0.1 * inch))
	story.append(Paragraph("— RollingStones Bot", styles['Normal']))
	try:
		doc.build(story)
		return out_path
	except Exception:
		return None
