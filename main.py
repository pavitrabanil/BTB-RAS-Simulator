"""BTB & RAS Architecture Simulator - desktop front end.

Place this file in the same folder as btb_ras_simulator.py.
Expected project structure:
CA_BTB_RAS_Simulator/
    source_code/
        main.py
        btb_ras_simulator.py
    test_traces/
        sample_trace.txt
        ras_test_trace.txt

Install dependencies:
    pip install customtkinter matplotlib reportlab
"""

import csv
import os
import platform
import re
import subprocess
import sys
import tempfile
import textwrap
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from xml.sax.saxutils import escape

import customtkinter as ctk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.figure import Figure
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as pdf_canvas
from reportlab.platypus import (
    HRFlowable, Image, KeepTogether, PageBreak, Paragraph,
    Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle
)


# ---------------- CONFIGURATION ----------------

SOURCE_FOLDER = Path(__file__).resolve().parent
PROJECT_FOLDER = SOURCE_FOLDER.parent
SIMULATOR_FILE = SOURCE_FOLDER / "btb_ras_simulator.py"
TRACE_FOLDER = PROJECT_FOLDER / "test_traces"
DEFAULT_TRACE = TRACE_FOLDER / "sample_trace.txt"
TIMEOUT_SECONDS = 30
APP_VERSION = "1.0.0"

BG = ("#F1F5F9", "#0D1420")
PANEL = ("#FFFFFF", "#111B2C")
CARD = ("#FFFFFF", "#172338")
BORDER = ("#D8E0EA", "#26344C")
FIELD = ("#F8FAFC", "#0A111E")
TEXT = ("#0F172A", "#E8EEF8")
MUTED = ("#64748B", "#8FA2BD")
ACCENT = ("#2563EB", "#3B82F6")
ACCENT_HOVER = ("#1D4ED8", "#2563EB")
NEUTRAL = ("#E2E8F0", "#26344C")
NEUTRAL_HOVER = ("#CBD5E1", "#334461")
GOOD = ("#059669", "#34D399")
WARN = ("#D97706", "#FBBF24")
BAD = ("#DC2626", "#F87171")

PATTERNS = {
    "accuracy": r"Overall Prediction Accuracy:\s*([\d.]+)%",
    "hits": r"BTB Hits:\s*(\d+)",
    "misses": r"BTB Misses:\s*(\d+)",
    "correct": r"Correct Predictions:\s*(\d+)",
    "mispredictions": r"Mispredictions:\s*(\d+)",
    "direction": r"Direction Accuracy:\s*([\d.]+)%",
    "ras": r"RAS Accuracy:\s*([\d.]+)%",
    "penalty": r"Estimated Misprediction Penalty:\s*(\d+)",
}

METRICS = [
    ("accuracy", "Overall accuracy", True),
    ("direction", "Direction accuracy", True),
    ("ras", "RAS accuracy", True),
    ("penalty", "Penalty (cycles)", False),
    ("hits", "BTB hits", False),
    ("misses", "BTB misses", False),
    ("correct", "Correct predictions", False),
    ("mispredictions", "Mispredictions", False),
]


def parse_metrics(output):
    result = {}
    for key, pattern in PATTERNS.items():
        match = re.search(pattern, output)
        if match:
            try:
                result[key] = float(match.group(1))
            except ValueError:
                pass
    return result


def format_metric(metrics, key, is_percentage):
    if key not in metrics:
        return "—"
    if is_percentage:
        return f"{metrics[key]:.2f}%"
    return f"{int(metrics[key]):,}"


def validate_trace(text):
    """Return None if the trace is usable, otherwise what is wrong with it."""
    instructions = 0
    for number, line in enumerate(text.splitlines(), start=1):
        parts = line.split()
        if not parts:
            continue
        kind = parts[0].upper()
        try:
            if kind in ("BRANCH", "JUMP", "CALL"):
                int(parts[1])
                int(parts[2])
                if (kind == "BRANCH"
                        and parts[3].upper() not in ("TAKEN", "NOT_TAKEN")):
                    raise ValueError
            elif kind == "RETURN":
                int(parts[1])
            else:
                raise ValueError
        except (ValueError, IndexError):
            return (
                f"Line {number} is not a valid instruction:\n"
                f"{line.strip()[:80]}\n\nExpected one of:\n"
                "BRANCH pc target TAKEN|NOT_TAKEN\n"
                "JUMP pc target\nCALL pc target\nRETURN address"
            )
        instructions += 1
    return None if instructions else "The trace file is empty."


def engine_settings():
    """Read the hardware settings from the simulator's own source file."""
    try:
        source = SIMULATOR_FILE.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        source = ""

    def value(name):
        match = re.search(
            rf"^{name}\s*=\s*[\"']?(\w+)", source, re.MULTILINE
        )
        return match.group(1) if match else "Unknown"

    return [
        ("BTB capacity", f"{value('BTB_CAPACITY')} entries"),
        ("BTB replacement policy", value("REPLACEMENT_POLICY")),
        ("RAS capacity", f"{value('RAS_CAPACITY')} entries"),
        ("Misprediction penalty",
         f"{value('MISPREDICTION_PENALTY')} cycles"),
    ]


def shade(colour):
    return colour[1] if ctk.get_appearance_mode() == "Dark" else colour[0]


def font(size, weight="normal", family="Segoe UI"):
    return ctk.CTkFont(family=family, size=size, weight=weight)


def open_file(path):
    """Open a file with the operating system's default application."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError:
        pass


# ---------------- PDF REPORT ----------------
# REPORT-SECTION-START

REPORT_NAVY = colors.HexColor("#0F2A4A")
REPORT_BLUE = colors.HexColor("#2563EB")
REPORT_LIGHT = colors.HexColor("#F1F5F9")
REPORT_LINE = colors.HexColor("#CBD5E1")
REPORT_TEXT = colors.HexColor("#1E293B")
REPORT_MUTED = colors.HexColor("#64748B")

REPORT_TITLE = "Branch Prediction Performance Evaluation Report"
REPORT_HEADER = "BTB & RAS Architecture Simulator"

METRIC_DESCRIPTIONS = {
    "accuracy": "Share of all predictions that were correct.",
    "direction": "Taken / not-taken accuracy of the two-bit predictor.",
    "ras": "Share of returns whose target the RAS predicted correctly.",
    "penalty": "Estimated pipeline cycles lost to mispredictions.",
    "hits": "BTB lookups that found a matching entry.",
    "misses": "BTB lookups with no matching entry.",
    "correct": "Predictions that matched the actual outcome.",
    "mispredictions": "Predictions that differed from the actual outcome.",
}


def rate(value):
    """Convert an accuracy percentage into (label, hex colour)."""
    if value >= 95:
        return "Excellent", "#047857"
    if value >= 90:
        return "Very good", "#059669"
    if value >= 80:
        return "Good", "#2563EB"
    if value >= 70:
        return "Moderate", "#D97706"
    return "Poor", "#DC2626"


def render_chart(labels, values, percentage=False, kind="bar", colours=None):
    """Render a print-friendly chart (always light theme) to a PNG buffer."""
    figure = Figure(figsize=(4.2, 2.6), dpi=200, layout="constrained")
    axis = figure.add_subplot(111)
    ink, grid = "#334155", "#E2E8F0"
    palette = colours or ["#2563EB", "#D97706", "#059669"]

    if kind == "line":
        axis.plot(labels, values, marker="o", linewidth=2, color=palette[0])
        for x, y in zip(labels, values):
            axis.annotate(
                f"{y:.1f}%", (x, y), textcoords="offset points",
                xytext=(0, 7), ha="center", fontsize=7, color=ink
            )
        axis.set_xlabel("Run number", color=ink, fontsize=8)
    else:
        bars = axis.bar(
            labels, values, width=0.55, color=palette[:len(values)]
        )
        axis.bar_label(
            bars,
            labels=[
                f"{v:.1f}%" if percentage else f"{int(v):,}" for v in values
            ],
            color=ink, padding=3, fontsize=8
        )

    top = 100 if percentage else max(max(values), 1)
    axis.set_ylim(0, top * 1.18)
    axis.set_ylabel("Percent" if percentage else "Count",
                    color=ink, fontsize=8)
    axis.tick_params(colors=ink, length=0, labelsize=8)
    axis.grid(axis="y", color=grid, linewidth=0.8)
    axis.set_axisbelow(True)
    for side, spine in axis.spines.items():
        spine.set_visible(side == "bottom")
        spine.set_color(grid)

    buffer = BytesIO()
    figure.savefig(buffer, format="png", facecolor="white")
    buffer.seek(0)
    return buffer


class NumberedCanvas(pdf_canvas.Canvas):
    """Canvas that draws the running header and 'Page x of y' footer."""

    report_id = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_pages = []

    def showPage(self):
        self._saved_pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._saved_pages)
        for state in self._saved_pages:
            self.__dict__.update(state)
            self._decorate(total)
            super().showPage()
        super().save()

    def _decorate(self, total):
        width, height = A4
        self.saveState()
        self.setFont("Helvetica", 8)
        self.setFillColor(REPORT_MUTED)
        self.setStrokeColor(REPORT_LINE)

        if self._pageNumber > 1:
            self.drawString(20 * mm, height - 13 * mm, REPORT_HEADER)
            self.drawRightString(
                width - 20 * mm, height - 13 * mm, self.report_id
            )
            self.setLineWidth(0.6)
            self.line(
                20 * mm, height - 15 * mm, width - 20 * mm, height - 15 * mm
            )

        self.line(20 * mm, 15 * mm, width - 20 * mm, 15 * mm)
        self.drawString(
            20 * mm, 10 * mm,
            "Generated automatically - educational prototype, "
            "not a cycle-accurate processor model."
        )
        self.drawRightString(
            width - 20 * mm, 10 * mm, f"Page {self._pageNumber} of {total}"
        )
        self.restoreState()


class ReportBuilder:
    """Builds a structured, official-style PDF report for one run."""

    WIDTH = 170 * mm

    def __init__(self, run, history):
        self.run = run
        self.metrics = run["metrics"]
        self.history = history
        self.generated = datetime.now()
        self.report_id = (
            f"BTB-{self.generated:%Y%m%d}-{run['number']:03d}"
        )
        self.section = 0
        self.figure = 0
        self.styles = self._make_styles()

    # ---------- styles & small helpers ----------

    @staticmethod
    def _make_styles():
        base = dict(fontName="Helvetica", textColor=REPORT_TEXT)
        return {
            "body": ParagraphStyle(
                "body", fontSize=10, leading=14.5, alignment=TA_JUSTIFY,
                spaceAfter=6, **base
            ),
            "h1": ParagraphStyle(
                "h1", fontName="Helvetica-Bold", fontSize=14, leading=18,
                textColor=REPORT_NAVY, spaceBefore=14, spaceAfter=3
            ),
            "h2": ParagraphStyle(
                "h2", fontName="Helvetica-Bold", fontSize=11, leading=14,
                textColor=REPORT_BLUE, spaceBefore=8, spaceAfter=3
            ),
            "cell": ParagraphStyle(
                "cell", fontSize=8.5, leading=11, **base
            ),
            "cell_bold": ParagraphStyle(
                "cell_bold", fontName="Helvetica-Bold", fontSize=8.5,
                leading=11, textColor=REPORT_NAVY
            ),
            "caption": ParagraphStyle(
                "caption", fontName="Helvetica-Oblique", fontSize=8,
                leading=10, textColor=REPORT_MUTED, alignment=TA_CENTER,
                spaceBefore=2
            ),
            "kpi_value": ParagraphStyle(
                "kpi_value", fontName="Helvetica-Bold", fontSize=18,
                leading=22, textColor=REPORT_NAVY, alignment=TA_CENTER
            ),
            "kpi_label": ParagraphStyle(
                "kpi_label", fontSize=8, leading=10,
                textColor=REPORT_MUTED, alignment=TA_CENTER
            ),
            "bullet": ParagraphStyle(
                "bullet", fontSize=10, leading=14, leftIndent=14,
                bulletIndent=2, spaceAfter=4, alignment=TA_JUSTIFY, **base
            ),
            "toc": ParagraphStyle(
                "toc", fontSize=9.5, leading=12, spaceAfter=1, **base
            ),
            "mono": ParagraphStyle(
                "mono", fontName="Courier", fontSize=7.5, leading=9.5,
                textColor=REPORT_TEXT
            ),
        }

    def p(self, text, style="body"):
        return Paragraph(text, self.styles[style])

    def heading(self, title):
        self.section += 1
        return [
            self.p(f"{self.section}. {escape(title)}", "h1"),
            HRFlowable(
                width="100%", thickness=0.8, color=REPORT_LINE,
                spaceAfter=6
            ),
        ]

    def table(self, data, widths, header=True, label_column=False):
        table = Table(data, colWidths=widths, repeatRows=1 if header else 0)
        style = [
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("GRID", (0, 0), (-1, -1), 0.4, REPORT_LINE),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ]
        if header:
            style += [
                ("BACKGROUND", (0, 0), (-1, 0), REPORT_NAVY),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1),
                 [colors.white, REPORT_LIGHT]),
            ]
        if label_column:
            style.append(("BACKGROUND", (0, 0), (0, -1), REPORT_LIGHT))
        table.setStyle(TableStyle(style))
        return table

    def head_cell(self, text):
        return Paragraph(
            f'<font color="white"><b>{escape(text)}</b></font>',
            self.styles["cell"]
        )

    @staticmethod
    def pct(value):
        return "N/A" if value is None else f"{value:.2f}%"

    @staticmethod
    def num(value):
        return "N/A" if value is None else f"{int(value):,}"

    # ---------- derived figures ----------

    def derived(self):
        m = self.metrics
        hits, misses = m.get("hits"), m.get("misses")
        correct, wrong = m.get("correct"), m.get("mispredictions")
        penalty = m.get("penalty")

        d = {}
        if hits is not None and misses is not None and hits + misses > 0:
            d["btb_total"] = hits + misses
            d["btb_rate"] = hits / (hits + misses) * 100
        if correct is not None and wrong is not None and correct + wrong > 0:
            d["pred_total"] = correct + wrong
            d["recomputed"] = correct / (correct + wrong) * 100
            d["miss_rate"] = wrong / (correct + wrong) * 100
        if penalty is not None and wrong:
            d["penalty_each"] = penalty / wrong
        if penalty is not None and d.get("pred_total"):
            d["penalty_per_prediction"] = penalty / d["pred_total"]
        return d

    def previous_run(self):
        index = self.run["number"] - 2
        if 0 <= index < len(self.history):
            return self.history[index]
        return None

    # ---------- sections ----------

    def cover(self):
        run = self.run
        band = Table(
            [[Paragraph(
                '<font color="#93C5FD" size="10"><b>TECHNICAL REPORT</b>'
                "</font><br/><br/>"
                f'<font color="white" size="25"><b>'
                "Branch Prediction<br/>Performance Evaluation</b></font>"
                "<br/><br/>"
                '<font color="#CBD5E1" size="12">'
                "BTB &amp; RAS Architecture Simulator</font>",
                ParagraphStyle("cover", leading=30)
            )]],
            colWidths=[self.WIDTH]
        )
        band.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), REPORT_NAVY),
            ("LEFTPADDING", (0, 0), (-1, -1), 22),
            ("RIGHTPADDING", (0, 0), (-1, -1), 22),
            ("TOPPADDING", (0, 0), (-1, -1), 28),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 28),
            ("LINEBELOW", (0, 0), (-1, -1), 4, REPORT_BLUE),
        ]))

        info = [
            ["Report ID", self.report_id],
            ["Date of issue", f"{self.generated:%d %B %Y, %H:%M}"],
            ["Simulation run", f"Run {run['number']} of {len(self.history)}"],
            ["Trace evaluated", escape(run["trace"])],
            ["Prepared by", "BTB & RAS Architecture Simulator "
                            "(automated analysis)"],
            ["Classification", "Educational / prototype evaluation"],
        ]
        rows = [
            [self.p(f"<b>{label}</b>", "cell_bold"),
             self.p(escape(value) if label != "Trace evaluated" else value,
                    "cell")]
            for label, value in info
        ]

        contents = [
            "Executive Summary", "Simulation Configuration",
            "Results Overview", "Visual Analysis",
            "Analysis and Interpretation", "Recommendations",
            "Run History Comparison", "Methodology and Limitations",
            "Conclusion", "Appendix A - Trace Excerpt",
            "Appendix B - Raw Simulator Output",
        ]
        toc = [
            self.p(
                f"{i}. {name}" if i <= 9 else name, "toc"
            )
            for i, name in enumerate(contents, start=1)
        ]

        return [
            Spacer(1, 4 * mm), band, Spacer(1, 8 * mm),
            self.p("Document Control", "h2"),
            self.table(rows, [45 * mm, 125 * mm], header=False,
                       label_column=True),
            Spacer(1, 6 * mm),
            self.p("Contents", "h2"),
            *toc,
            PageBreak(),
        ]

    def kpi_row(self):
        d = self.derived()
        m = self.metrics
        items = [
            (self.pct(m.get("accuracy")), "Overall accuracy"),
            (self.pct(d.get("btb_rate")), "BTB hit rate"),
            (self.pct(m.get("ras")), "RAS accuracy"),
            (self.num(m.get("penalty")), "Penalty (cycles)"),
        ]
        cells = [[
            [Paragraph(value, self.styles["kpi_value"]),
             Paragraph(label, self.styles["kpi_label"])]
            for value, label in items
        ]]
        table = Table(cells, colWidths=[self.WIDTH / 4] * 4)
        table.setStyle(TableStyle([
            ("BOX", (0, 0), (-1, -1), 0.6, REPORT_LINE),
            ("INNERGRID", (0, 0), (-1, -1), 0.6, REPORT_LINE),
            ("BACKGROUND", (0, 0), (-1, -1), REPORT_LIGHT),
            ("TOPPADDING", (0, 0), (-1, -1), 10),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        return table

    def executive_summary(self):
        run, m, d = self.run, self.metrics, self.derived()
        accuracy = m.get("accuracy")

        text = (
            f"This report presents the results of simulation run "
            f"{run['number']}, which evaluated the trace file "
            f"<b>{escape(run['trace'])}</b> using a Branch Target Buffer "
            f"(BTB), a two-bit saturating-counter direction predictor and a "
            f"Return Address Stack (RAS). "
        )
        if accuracy is not None:
            label, colour = rate(accuracy)
            text += (
                f"The predictor achieved an overall accuracy of "
                f"<b>{accuracy:.2f}%</b>, an overall rating of "
                f'<font color="{colour}"><b>{label}</b></font>. '
            )
        if "pred_total" in d:
            text += (
                f"Of {int(d['pred_total']):,} predictions, "
                f"{int(m['correct']):,} were correct and "
                f"{int(m['mispredictions']):,} were mispredicted. "
            )
        if "penalty" in m:
            text += (
                f"The mispredictions are estimated to cost "
                f"<b>{int(m['penalty']):,} cycles</b> of pipeline "
                f"penalty. "
            )
        if "btb_rate" in d:
            text += (
                f"The BTB served {d['btb_rate']:.1f}% of lookups "
                f"successfully."
            )

        return [
            *self.heading("Executive Summary"),
            self.p(text), Spacer(1, 4), self.kpi_row(), Spacer(1, 4),
        ]

    def configuration(self):
        run = self.run
        rows = [
            ["Trace file", escape(run["trace"])],
            ["Trace location", escape(run.get("trace_path", "-"))],
            ["Trace size", f"{run.get('trace_lines', 0):,} non-empty lines"],
            ["Simulation engine", "btb_ras_simulator.py"],
            ["Run started", run["timestamp"].strftime("%d %B %Y, %H:%M:%S")],
            ["Execution time", f"{run.get('elapsed', 0):.2f} seconds"],
            ["Timeout limit", f"{TIMEOUT_SECONDS} seconds"],
            ["Python runtime", platform.python_version()],
            ["Platform", escape(f"{platform.system()} {platform.release()}")],
        ]
        data = [
            [self.p(f"<b>{a}</b>", "cell_bold"), self.p(b, "cell")]
            for a, b in rows
        ]
        return [
            *self.heading("Simulation Configuration"),
            self.p(
                "The table below records the conditions under which the "
                "simulation was executed so that the result can be "
                "reproduced and audited."
            ),
            self.table(data, [45 * mm, 125 * mm], header=False,
                       label_column=True),
        ]

    def results(self):
        m, d = self.metrics, self.derived()
        data = [[
            self.head_cell("Metric"), self.head_cell("Value"),
            self.head_cell("Assessment"), self.head_cell("Description"),
        ]]
        for key, title, percentage in METRICS:
            value = format_metric(m, key, percentage)
            value = "N/A" if value == "—" else value
            if percentage and key in m:
                label, colour = rate(m[key])
                assessment = f'<font color="{colour}"><b>{label}</b></font>'
            else:
                assessment = "Informational"
            data.append([
                self.p(f"<b>{title}</b>", "cell_bold"),
                self.p(value, "cell"),
                self.p(assessment, "cell"),
                self.p(METRIC_DESCRIPTIONS[key], "cell"),
            ])

        derived_rows = [[
            self.head_cell("Derived indicator"), self.head_cell("Value"),
            self.head_cell("Calculation"),
        ]]
        items = [
            ("BTB hit rate", d.get("btb_rate"), "{:.2f}%",
             "hits / (hits + misses)"),
            ("Misprediction rate", d.get("miss_rate"), "{:.2f}%",
             "mispredictions / total predictions"),
            ("Penalty per misprediction", d.get("penalty_each"),
             "{:.2f} cycles", "penalty / mispredictions"),
            ("Penalty per prediction", d.get("penalty_per_prediction"),
             "{:.3f} cycles", "penalty / total predictions"),
        ]
        for name, value, fmt, formula in items:
            derived_rows.append([
                self.p(f"<b>{name}</b>", "cell_bold"),
                self.p("N/A" if value is None else fmt.format(value),
                       "cell"),
                self.p(formula, "cell"),
            ])

        integrity = self.integrity_note()

        return [
            *self.heading("Results Overview"),
            self.p(
                "The figures below were extracted directly from the "
                "simulator output. Percentage metrics are rated on a "
                "five-level scale: Excellent (95% and above), Very good "
                "(90-94.99%), Good (80-89.99%), Moderate (70-79.99%) and "
                "Poor (below 70%)."
            ),
            self.p("Table 1: Reported metrics", "h2"),
            self.table(data, [36 * mm, 24 * mm, 26 * mm, 84 * mm]),
            Spacer(1, 6),
            self.p("Table 2: Derived indicators", "h2"),
            self.table(derived_rows, [56 * mm, 34 * mm, 80 * mm]),
            Spacer(1, 4),
            self.p(integrity),
        ]

    def integrity_note(self):
        d, m = self.derived(), self.metrics
        if "recomputed" not in d or "accuracy" not in m:
            return (
                "<b>Data integrity:</b> a cross-check of the reported "
                "accuracy was not possible because the correct and "
                "mispredicted counts were not both reported."
            )
        gap = abs(d["recomputed"] - m["accuracy"])
        if gap <= 0.05:
            return (
                f"<b>Data integrity:</b> the reported overall accuracy "
                f"({m['accuracy']:.2f}%) matches the value recomputed from "
                f"the prediction counts ({d['recomputed']:.2f}%), which "
                f"confirms that the reported figures are internally "
                f"consistent."
            )
        return (
            f"<b>Data integrity:</b> the reported overall accuracy "
            f"({m['accuracy']:.2f}%) differs from the value recomputed from "
            f"the correct and mispredicted counts ({d['recomputed']:.2f}%). "
            f"This can occur when the simulator measures accuracy over a "
            f"different population of instructions, and should be "
            f"verified against the simulator's definition."
        )

    def charts(self):
        m = self.metrics
        pairs = []

        def pick(fields):
            present = [(k, l) for k, l in fields if k in m]
            return [l for _, l in present], [m[k] for k, _ in present]

        labels, values = pick(
            [("correct", "Correct"), ("mispredictions", "Mispredicted")]
        )
        if values:
            pairs.append((
                "Prediction outcomes",
                render_chart(labels, values,
                             colours=["#059669", "#DC2626"])
            ))

        labels, values = pick([("hits", "Hits"), ("misses", "Misses")])
        if values:
            pairs.append((
                "BTB hits and misses",
                render_chart(labels, values,
                             colours=["#2563EB", "#D97706"])
            ))

        labels, values = pick([
            ("accuracy", "Overall"), ("direction", "Direction"),
            ("ras", "RAS")
        ])
        if values:
            pairs.append((
                "Accuracy by predictor",
                render_chart(labels, values, percentage=True,
                             colours=["#2563EB", "#D97706", "#059669"])
            ))

        runs = [r for r in self.history if "accuracy" in r["metrics"]]
        if len(runs) >= 2:
            pairs.append((
                "Overall accuracy across runs",
                render_chart(
                    [str(r["number"]) for r in runs],
                    [r["metrics"]["accuracy"] for r in runs],
                    percentage=True, kind="line"
                )
            ))

        image_width = 80 * mm
        image_height = image_width * 2.6 / 4.2
        cells = []
        for caption, buffer in pairs:
            self.figure += 1
            cells.append([
                Image(buffer, width=image_width, height=image_height),
                self.p(f"Figure {self.figure}: {caption}", "caption"),
            ])

        rows = [cells[i:i + 2] for i in range(0, len(cells), 2)]
        for row in rows:
            while len(row) < 2:
                row.append("")

        content = [
            *self.heading("Visual Analysis"),
            self.p(
                "The charts below summarise the outcome of the simulation. "
                "They are rendered with a print-friendly colour scheme."
            ),
        ]
        if not rows:
            content.append(self.p("No chart data was available."))
            return content

        grid = Table(rows, colWidths=[self.WIDTH / 2] * 2)
        grid.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
        ]))
        content.append(grid)
        if len(runs) < 2:
            content.append(self.p(
                "A trend chart is added automatically once two or more "
                "runs have been completed in the same session."
            ))
        return content

    # ---------- interpretation ----------

    def findings(self):
        m, d = self.metrics, self.derived()
        findings = []

        # Overall accuracy
        accuracy = m.get("accuracy")
        if accuracy is not None:
            label, _ = rate(accuracy)
            if accuracy >= 95:
                meaning = (
                    "Almost every control-transfer instruction was resolved "
                    "correctly, so very few pipeline flushes would be "
                    "expected for this workload."
                )
            elif accuracy >= 90:
                meaning = (
                    "Most control-transfer instructions were resolved "
                    "correctly. A small residue of mispredictions remains "
                    "and would cause occasional pipeline flushes."
                )
            elif accuracy >= 80:
                meaning = (
                    "A noticeable fraction of predictions failed. In a "
                    "deeply pipelined processor this level of accuracy "
                    "would produce a visible loss of throughput."
                )
            else:
                meaning = (
                    "A substantial share of predictions failed. Branch "
                    "mispredictions would be a significant performance "
                    "bottleneck for this workload."
                )
            findings.append((
                "Overall prediction accuracy",
                f"Overall accuracy was {accuracy:.2f}% ({label}). "
                f"{meaning}"
            ))

        # BTB
        if "btb_rate" in d:
            rate_value = d["btb_rate"]
            if rate_value >= 90:
                meaning = (
                    "The buffer is holding the working set of branch "
                    "targets effectively, and target lookups rarely fall "
                    "back to a slower path."
                )
            elif rate_value >= 70:
                meaning = (
                    "Hit behaviour is moderate. A portion of the misses is "
                    "probably compulsory (first-encounter) misses, which "
                    "cannot be avoided, but the remainder may indicate "
                    "pressure on the buffer capacity."
                )
            else:
                meaning = (
                    "The hit rate is low. This is typical of short traces "
                    "in which most branch addresses are seen for the first "
                    "time, but on a longer trace it would suggest that the "
                    "working set exceeds the BTB capacity and that LRU "
                    "replacement is evicting entries before they are "
                    "reused."
                )
            findings.append((
                "Branch Target Buffer behaviour",
                f"The BTB recorded {int(m['hits']):,} hits and "
                f"{int(m['misses']):,} misses, a hit rate of "
                f"{rate_value:.2f}%. {meaning}"
            ))

        # Direction
        direction = m.get("direction")
        if direction is not None:
            if direction >= 90:
                meaning = (
                    "The two-bit saturating counters are tracking "
                    "branch behaviour well, which is expected for loops "
                    "and branches with a strongly biased outcome."
                )
            elif direction >= 75:
                meaning = (
                    "Some branches change direction frequently enough to "
                    "defeat the two-bit counters. Alternating or "
                    "data-dependent branches are the usual cause."
                )
            else:
                meaning = (
                    "Many branches are behaving irregularly relative to "
                    "their recent history. A simple per-address counter "
                    "cannot capture correlated or alternating patterns, so "
                    "a history-based predictor would be expected to do "
                    "better on this trace."
                )
            findings.append((
                "Direction prediction",
                f"Direction accuracy was {direction:.2f}% "
                f"({rate(direction)[0]}). {meaning}"
            ))

        # RAS
        ras = m.get("ras")
        if ras is not None:
            if ras >= 100:
                meaning = (
                    "Every return target was predicted correctly, which "
                    "indicates that calls and returns are properly nested "
                    "and that call depth stayed within the stack capacity."
                )
            elif ras >= 90:
                meaning = (
                    "Most returns were predicted correctly. The remaining "
                    "failures usually arise from call depth exceeding the "
                    "stack capacity or from calls and returns that are not "
                    "perfectly paired."
                )
            else:
                meaning = (
                    "A large share of returns were mispredicted. Likely "
                    "causes are deep or recursive call chains overflowing "
                    "the fixed-size stack, or unbalanced call and return "
                    "instructions in the trace."
                )
            findings.append((
                "Return Address Stack",
                f"RAS accuracy was {ras:.2f}% ({rate(ras)[0]}). {meaning}"
            ))
        else:
            findings.append((
                "Return Address Stack",
                "No RAS accuracy was reported for this run. The trace may "
                "contain no call and return instructions, in which case "
                "the RAS was not exercised and no conclusion about it can "
                "be drawn."
            ))

        # Penalty
        if "penalty" in m:
            text = (
                f"The estimated misprediction penalty was "
                f"{int(m['penalty']):,} cycles"
            )
            if "penalty_each" in d:
                text += (
                    f", equivalent to {d['penalty_each']:.2f} cycles per "
                    f"misprediction"
                )
            text += ". "
            if m["penalty"] > 0:
                saving = m["penalty"] * 0.10
                text += (
                    f"Because the penalty scales with the number of "
                    f"mispredictions, every 10% reduction in "
                    f"mispredictions would save about {saving:,.0f} "
                    f"cycles on this trace."
                )
            else:
                text += "No penalty cycles were incurred."
            findings.append(("Performance cost", text))

        # Comparison with previous run
        previous = self.previous_run()
        if (
            previous and "accuracy" in previous["metrics"]
            and "accuracy" in m
        ):
            delta = m["accuracy"] - previous["metrics"]["accuracy"]
            if abs(delta) < 0.005:
                change = "unchanged"
            else:
                change = (
                    f"{'an improvement' if delta > 0 else 'a decline'} of "
                    f"{abs(delta):.2f} percentage points"
                )
            findings.append((
                "Comparison with the previous run",
                f"Compared with run {previous['number']} "
                f"({escape(previous['trace'])}), overall accuracy is "
                f"{change}. Differences between runs of different traces "
                f"reflect the workload as much as the predictor."
            ))

        return findings

    def interpretation(self):
        content = [
            *self.heading("Analysis and Interpretation"),
            self.p(
                "This section interprets each result and relates it to the "
                "behaviour of the underlying hardware structure."
            ),
        ]
        for title, text in self.findings():
            content.append(KeepTogether([
                self.p(escape(title), "h2"), self.p(text)
            ]))
        return content

    def recommendations(self):
        m, d = self.metrics, self.derived()
        items = []

        if d.get("btb_rate", 100) < 90:
            items.append(
                "Evaluate a larger BTB, or run a longer trace, to "
                "separate unavoidable first-encounter misses from "
                "capacity misses."
            )
        if m.get("direction", 100) < 90:
            items.append(
                "Consider extending the direction predictor with "
                "branch-history information (for example a gshare or "
                "two-level adaptive scheme) to capture correlated and "
                "alternating branch patterns."
            )
        if m.get("ras", 100) < 100:
            items.append(
                "Verify that calls and returns in the trace are balanced, "
                "and test a deeper Return Address Stack if the trace "
                "contains deep or recursive call chains."
            )
        if m.get("accuracy", 0) >= 95:
            items.append(
                "No immediate change is required for this workload. "
                "Retain the current configuration as a baseline for "
                "comparison."
            )
        elif m.get("accuracy", 100) < 80:
            items.append(
                "Prioritise reducing mispredictions, since the accuracy "
                "achieved on this trace leaves a considerable performance "
                "penalty."
            )

        items.append(
            "Repeat the evaluation with additional traces that include "
            "tight loops, nested calls, recursion and indirect jumps, "
            "so that conclusions do not rest on a single workload."
        )

        content = [
            *self.heading("Recommendations"),
            self.p(
                "Based on the results above, the following actions are "
                "suggested:"
            ),
        ]
        for number, item in enumerate(items, start=1):
            content.append(Paragraph(
                item, self.styles["bullet"], bulletText=f"{number}."
            ))
        return content

    def history_section(self):
        data = [[
            self.head_cell(t) for t in
            ["#", "Time", "Trace", "Overall", "Direction", "RAS", "Penalty"]
        ]]
        for run in self.history:
            mark = " *" if run is self.run else ""
            m = run["metrics"]
            data.append([
                self.p(f"{run['number']}{mark}", "cell"),
                self.p(run["time"], "cell"),
                self.p(escape(run["trace"]), "cell"),
                self.p(format_metric(m, "accuracy", True), "cell"),
                self.p(format_metric(m, "direction", True), "cell"),
                self.p(format_metric(m, "ras", True), "cell"),
                self.p(format_metric(m, "penalty", False), "cell"),
            ])
        widths = [14, 22, 52, 22, 22, 18, 20]
        return [
            *self.heading("Run History Comparison"),
            self.p(
                "All runs completed in the current session are listed "
                "below. The run covered by this report is marked with an "
                "asterisk (*)."
            ),
            self.table(data, [w * mm for w in widths]),
        ]

    def methodology(self):
        return [
            *self.heading("Methodology and Limitations"),
            self.p("Models simulated", "h2"),
            self.p(
                "<b>Branch Target Buffer:</b> a fully associative buffer "
                "that stores the target address of previously seen "
                "control-transfer instructions, using Least Recently Used "
                "(LRU) replacement. <b>Direction predictor:</b> a "
                "two-bit saturating counter kept per conditional-branch "
                "address. <b>Return Address Stack:</b> a fixed-capacity "
                "stack that pushes the return address on a call and pops "
                "it to predict the target of a return."
            ),
            self.p("Metric definitions", "h2"),
            self.p(
                "Overall accuracy is the proportion of correct "
                "predictions among all predictions made. Direction "
                "accuracy covers only the taken / not-taken decision of "
                "conditional branches. RAS accuracy covers only return "
                "instructions. The misprediction penalty is the "
                "simulator's estimate of pipeline cycles lost to flushes."
            ),
            self.p("Limitations", "h2"),
            self.p(
                "This prototype is intended for educational and "
                "demonstration purposes. It is a simplified, trace-driven "
                "model and does not reproduce the cycle-accurate "
                "behaviour of any specific processor. Results depend "
                "entirely on the supplied trace and should not be "
                "generalised to other workloads without further "
                "evaluation."
            ),
        ]

    def conclusion(self):
        m, d = self.metrics, self.derived()
        accuracy = m.get("accuracy")
        if accuracy is None:
            text = (
                "The simulator did not report an overall accuracy, so no "
                "overall conclusion can be drawn from this run."
            )
        else:
            label, _ = rate(accuracy)
            text = (
                f"On the trace <b>{escape(self.run['trace'])}</b> the "
                f"simulated front end achieved an overall prediction "
                f"accuracy of {accuracy:.2f}%, rated "
                f"<b>{label.lower()}</b>."
            )
            if "btb_rate" in d:
                text += (
                    f" The BTB hit rate was {d['btb_rate']:.2f}%"
                )
                text += (
                    f" and the estimated penalty was "
                    f"{int(m['penalty']):,} cycles."
                    if "penalty" in m else "."
                )
            text += (
                " The recommendations in Section 6 identify the most "
                "effective next steps for improving or validating this "
                "result."
            )
        return [*self.heading("Conclusion"), self.p(text)]

    def appendices(self):
        run = self.run
        excerpt = run.get("trace_excerpt", "")
        raw = run["output"].strip("\n")

        def wrap(text, width=105):
            lines = []
            for line in text.splitlines():
                lines.extend(
                    textwrap.wrap(
                        line.expandtabs(4), width,
                        drop_whitespace=False
                    ) or [""]
                )
            return "\n".join(lines)

        shown = min(run.get("trace_lines", 0), 25)
        return [
            PageBreak(),
            self.p("Appendix A - Trace Excerpt", "h1"),
            HRFlowable(width="100%", thickness=0.8, color=REPORT_LINE,
                       spaceAfter=6),
            self.p(
                f"First {shown} non-empty lines of "
                f"<b>{escape(run['trace'])}</b> "
                f"({run.get('trace_lines', 0):,} lines in total)."
            ),
            Preformatted(wrap(excerpt) or "(empty)", self.styles["mono"]),
            Spacer(1, 10),
            self.p("Appendix B - Raw Simulator Output", "h1"),
            HRFlowable(width="100%", thickness=0.8, color=REPORT_LINE,
                       spaceAfter=6),
            self.p(
                "Unmodified output of btb_ras_simulator.py for this run."
            ),
            Preformatted(wrap(raw) or "(empty)", self.styles["mono"]),
        ]

    # ---------- build ----------

    def build(self, path):
        document = SimpleDocTemplate(
            str(path), pagesize=A4,
            leftMargin=20 * mm, rightMargin=20 * mm,
            topMargin=22 * mm, bottomMargin=22 * mm,
            title=REPORT_TITLE, author=REPORT_HEADER,
            subject=f"Evaluation of {self.run['trace']}",
        )

        story = []
        story += self.cover()
        story += self.executive_summary()
        story += self.configuration()
        story += self.results()
        story += self.charts()
        story += self.interpretation()
        story += self.recommendations()
        story += self.history_section()
        story += self.methodology()
        story += self.conclusion()
        story += self.appendices()

        report_id = self.report_id

        class Canvas(NumberedCanvas):
            pass

        Canvas.report_id = report_id
        document.build(story, canvasmaker=Canvas)

# REPORT-SECTION-END


# ---------------- CHART WIDGET ----------------

class Chart(ctk.CTkFrame):
    def __init__(self, parent, title):
        super().__init__(
            parent, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=BORDER
        )
        ctk.CTkLabel(
            self, text=title, font=font(14, "bold"), text_color=TEXT
        ).pack(anchor="w", padx=16, pady=(12, 0))

        self.figure = Figure(figsize=(4, 2.2), dpi=100, layout="constrained")
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        self.canvas.get_tk_widget().pack(
            fill="both", expand=True, padx=8, pady=8
        )
        self.data = ([], [], False, "bar")

    def plot(self, labels, values, percentage=False, kind="bar"):
        self.data = (labels, values, percentage, kind)
        self.redraw()

    def redraw(self):
        labels, values, percentage, kind = self.data
        background = shade(CARD)
        text_colour = shade(MUTED)
        grid_colour = shade(BORDER)

        self.figure.clear()
        self.figure.set_facecolor(background)
        self.canvas.get_tk_widget().configure(
            bg=background, highlightthickness=0
        )
        axis = self.figure.add_subplot(111)
        axis.set_facecolor(background)

        if not values:
            axis.axis("off")
            axis.text(
                0.5, 0.5, "No data yet\nPress F5 to run a simulation",
                ha="center", va="center", color=text_colour,
                transform=axis.transAxes
            )
        else:
            suffix = "%" if percentage else ""
            if kind == "line":
                axis.plot(
                    labels, values, marker="o", linewidth=2,
                    color=shade(ACCENT)
                )
            else:
                colours = [shade(ACCENT), shade(WARN), shade(GOOD)]
                bars = axis.bar(
                    labels, values, width=0.55,
                    color=colours[:len(values)]
                )
                axis.bar_label(
                    bars,
                    labels=[
                        f"{value:.1f}%" if percentage else f"{int(value):,}"
                        for value in values
                    ],
                    color=shade(TEXT), padding=3
                )

            top = 100 if percentage else max(max(values), 1)
            axis.set_ylim(0, top * 1.18)
            axis.set_ylabel("Percent" if suffix else "Count",
                            color=text_colour)
            axis.tick_params(colors=text_colour, length=0)
            axis.grid(axis="y", color=grid_colour, linewidth=0.8)
            axis.set_axisbelow(True)
            for side, spine in axis.spines.items():
                spine.set_visible(side == "bottom")
                spine.set_color(grid_colour)

        self.canvas.draw_idle()


# ---------------- MAIN APPLICATION ----------------

class SimulatorApp(ctk.CTk):
    PAGES = ["Dashboard", "Simulator", "Analytics", "History", "About"]

    def __init__(self):
        super().__init__()

        self.title("BTB & RAS Architecture Simulator")
        self.fit_to_screen()
        self.configure(fg_color=BG)

        self.trace_file = None
        self.metrics = {}
        self.last_output = ""
        self.history = []
        self.current_run = None
        self.process = None
        self.started = 0.0
        self.charts = []

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self.create_sidebar()
        self.create_toolbar()
        self.create_statusbar()
        self.create_pages()
        self.bind_shortcuts()
        self.apply_theme()
        self.show_page("Dashboard")

        if DEFAULT_TRACE.exists():
            self.load_trace(DEFAULT_TRACE)

        self.protocol("WM_DELETE_WINDOW", self.close)

    def fit_to_screen(self):
        scale = ctk.ScalingTracker.get_window_scaling(self)
        screen_width = int(self.winfo_screenwidth() / scale)
        screen_height = int(self.winfo_screenheight() / scale)
        width = min(1360, int(screen_width * 0.94))
        height = min(860, int(screen_height * 0.90))
        self.geometry(f"{width}x{height}")
        self.minsize(min(1000, width), min(620, height))

    # ---------------- LAYOUT ----------------

    def button(self, parent, text, command, primary=False, width=110):
        return ctk.CTkButton(
            parent, text=text, command=command, width=width, height=34,
            corner_radius=8,
            font=font(13, "bold" if primary else "normal"),
            fg_color=ACCENT if primary else NEUTRAL,
            hover_color=ACCENT_HOVER if primary else NEUTRAL_HOVER,
            text_color="#FFFFFF" if primary else TEXT
        )

    def create_sidebar(self):
        sidebar = ctk.CTkFrame(
            self, width=210, corner_radius=0, fg_color=PANEL
        )
        sidebar.grid(row=0, column=0, rowspan=2, sticky="nsew")
        sidebar.pack_propagate(False)

        ctk.CTkLabel(
            sidebar, text="BTB / RAS", font=font(24, "bold"),
            text_color=ACCENT
        ).pack(anchor="w", padx=22, pady=(22, 0))

        ctk.CTkLabel(
            sidebar, text="Architecture Simulator", font=font(12),
            text_color=MUTED
        ).pack(anchor="w", padx=22, pady=(0, 24))

        self.nav_buttons = {}
        for page in self.PAGES:
            nav = ctk.CTkButton(
                sidebar, text=page, anchor="w", height=40,
                corner_radius=8, font=font(14),
                fg_color="transparent", hover_color=NEUTRAL_HOVER,
                text_color=TEXT,
                command=lambda selected=page: self.show_page(selected)
            )
            nav.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[page] = nav

        self.scale_menu = ctk.CTkOptionMenu(
            sidebar,
            values=["80%", "90%", "100%", "110%", "125%", "150%"],
            command=self.change_scale
        )
        self.scale_menu.set("100%")
        self.scale_menu.pack(side="bottom", fill="x", padx=16, pady=(4, 18))

        ctk.CTkLabel(
            sidebar, text="Interface zoom", font=font(11), text_color=MUTED
        ).pack(side="bottom", anchor="w", padx=18)

        self.theme_switch = ctk.CTkSwitch(
            sidebar, text="Dark mode", font=font(12),
            text_color=TEXT, command=self.toggle_theme
        )
        self.theme_switch.select()
        self.theme_switch.pack(side="bottom", anchor="w", padx=18, pady=14)

    def create_toolbar(self):
        bar = ctk.CTkFrame(self, corner_radius=0, fg_color=PANEL)
        bar.grid(row=0, column=1, sticky="ew", padx=(1, 0))

        self.button(bar, "Open trace", self.open_trace).pack(
            side="left", padx=(16, 6), pady=12
        )
        self.run_button = self.button(
            bar, "▶  Run  (F5)", self.start_simulation,
            primary=True, width=130
        )
        self.run_button.pack(side="left", padx=6)

        self.stop_button = self.button(
            bar, "■  Stop", self.stop_simulation, width=90
        )
        self.stop_button.configure(state="disabled")
        self.stop_button.pack(side="left", padx=6)

        self.button(bar, "Export CSV", self.export_csv).pack(
            side="right", padx=(6, 16)
        )
        self.button(bar, "PDF report", self.save_report).pack(
            side="right", padx=6
        )
        self.button(bar, "Save charts", self.save_charts).pack(
            side="right", padx=6
        )

    def create_statusbar(self):
        bar = ctk.CTkFrame(self, height=30, corner_radius=0, fg_color=PANEL)
        bar.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(1, 0))

        self.status_label = ctk.CTkLabel(
            bar, text="● Ready", font=font(12), text_color=GOOD
        )
        self.status_label.pack(side="left", padx=16)

        self.trace_label = ctk.CTkLabel(
            bar, text="No trace loaded", font=font(12), text_color=MUTED
        )
        self.trace_label.pack(side="left", padx=16)

        engine_found = SIMULATOR_FILE.exists()
        ctk.CTkLabel(
            bar, font=font(12),
            text_color=MUTED if engine_found else BAD,
            text="Engine found" if engine_found
            else "btb_ras_simulator.py not found"
        ).pack(side="right", padx=16)

        self.progress = ctk.CTkProgressBar(
            bar, width=160, height=8, mode="indeterminate"
        )

    def create_pages(self):
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.grid(
            row=1, column=1, sticky="nsew", padx=18, pady=14
        )
        container.grid_columnconfigure(0, weight=1)
        container.grid_rowconfigure(0, weight=1)

        self.pages = {}
        for name in self.PAGES:
            page = ctk.CTkFrame(container, fg_color="transparent")
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[name] = page

        self.create_dashboard()
        self.create_simulator_page()
        self.create_analytics_page()
        self.create_history_page()
        self.create_about_page()

    def heading(self, page, title, subtitle):
        ctk.CTkLabel(
            page, text=title, font=font(22, "bold"), text_color=TEXT
        ).pack(anchor="w")
        ctk.CTkLabel(
            page, text=subtitle, font=font(12), text_color=MUTED
        ).pack(anchor="w", pady=(0, 10))

    def chart(self, parent, title, **grid_options):
        chart = Chart(parent, title)
        chart.grid(sticky="nsew", padx=5, pady=5, **grid_options)
        self.charts.append(chart)
        return chart

    # ---------------- PAGES ----------------

    def create_dashboard(self):
        page = self.pages["Dashboard"]
        self.heading(
            page, "Performance Dashboard",
            "Results of the latest simulation"
        )

        cards = ctk.CTkFrame(page, fg_color="transparent")
        cards.pack(fill="x")
        self.metric_labels = {}

        for index, (key, title, _) in enumerate(METRICS):
            row, column = divmod(index, 4)
            cards.grid_columnconfigure(column, weight=1, uniform="card")
            card = ctk.CTkFrame(
                cards, fg_color=CARD, corner_radius=12,
                border_width=1, border_color=BORDER
            )
            card.grid(
                row=row, column=column, sticky="nsew", padx=5, pady=5
            )
            ctk.CTkLabel(
                card, text=title, font=font(12), text_color=MUTED
            ).pack(anchor="w", padx=14, pady=(10, 0))

            value = ctk.CTkLabel(
                card, text="—", font=font(26, "bold"),
                text_color=ACCENT
            )
            value.pack(anchor="w", padx=14, pady=(0, 10))
            self.metric_labels[key] = value

        area = ctk.CTkFrame(page, fg_color="transparent")
        area.pack(fill="both", expand=True)
        area.grid_columnconfigure((0, 1), weight=1, uniform="chart")
        area.grid_rowconfigure(0, weight=1)

        self.outcome_chart = self.chart(
            area, "Prediction results", row=0, column=0
        )
        self.btb_chart = self.chart(
            area, "BTB performance", row=0, column=1
        )

    def create_simulator_page(self):
        page = self.pages["Simulator"]
        self.heading(
            page, "Simulation Centre",
            "View or edit the trace on the left, read the log on the right"
        )

        area = ctk.CTkFrame(page, fg_color="transparent")
        area.pack(fill="both", expand=True)
        area.grid_columnconfigure(0, weight=2, uniform="pane")
        area.grid_columnconfigure(1, weight=3, uniform="pane")
        area.grid_rowconfigure(0, weight=1)

        self.editor = self.text_pane(
            area, 0, "Trace editor",
            [("Save  (Ctrl+S)", self.save_trace)], undo=True
        )
        self.output_box = self.text_pane(
            area, 1, "Execution log",
            [("Clear", self.clear_output)]
        )
        self.output_box.configure(state="disabled")

    def text_pane(self, parent, column, title, actions, **options):
        card = ctk.CTkFrame(
            parent, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=BORDER
        )
        card.grid(
            row=0, column=column, sticky="nsew", padx=5, pady=5
        )

        header = ctk.CTkFrame(card, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=8)

        ctk.CTkLabel(
            header, text=title, font=font(14, "bold"), text_color=TEXT
        ).pack(side="left")

        for label, command in actions:
            self.button(header, label, command).pack(side="right")

        box = ctk.CTkTextbox(
            card, font=font(13, family="Consolas"),
            fg_color=FIELD, text_color=TEXT,
            corner_radius=8, wrap="none", **options
        )
        box.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        return box

    def create_analytics_page(self):
        page = self.pages["Analytics"]
        self.heading(
            page, "Performance Analytics",
            "Accuracy comparison and trend across runs"
        )

        area = ctk.CTkFrame(page, fg_color="transparent")
        area.pack(fill="both", expand=True)
        area.grid_columnconfigure(0, weight=1)
        area.grid_rowconfigure((0, 1), weight=1, uniform="chart")

        self.accuracy_chart = self.chart(
            area, "Accuracy by predictor", row=0, column=0
        )
        self.trend_chart = self.chart(
            area, "Overall accuracy by run number", row=1, column=0
        )

    def create_history_page(self):
        page = self.pages["History"]
        self.heading(
            page, "Run History",
            "Compare runs from this session. Double-click a row "
            "to reload its results."
        )

        card = ctk.CTkFrame(
            page, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=BORDER
        )
        card.pack(fill="both", expand=True)

        columns = ["run", "time", "trace"] + [
            key for key, _, _ in METRICS
        ]
        titles = [
            "#", "Time", "Trace", "Overall", "Direction",
            "RAS", "Penalty", "Hits", "Misses", "Correct", "Mispred."
        ]

        self.table = ttk.Treeview(
            card, columns=columns, show="headings",
            style="Runs.Treeview"
        )

        for column, title in zip(columns, titles):
            self.table.heading(column, text=title)
            self.table.column(
                column, anchor="center", width=80, minwidth=40
            )

        self.table.column("run", width=40)
        self.table.column("trace", width=170)
        self.table.pack(fill="both", expand=True, padx=10, pady=10)
        self.table.bind("<Double-1>", self.reload_run)

    def create_about_page(self):
        page = self.pages["About"]

        # Product banner
        banner = self.panel(page)
        banner.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            banner, text="BR", width=64, height=64, corner_radius=14,
            fg_color=ACCENT, text_color="#FFFFFF", font=font(22, "bold")
        ).pack(side="left", padx=18, pady=16)

        names = ctk.CTkFrame(banner, fg_color="transparent")
        names.pack(side="left")
        ctk.CTkLabel(
            names, text="BTB & RAS Architecture Simulator",
            font=font(21, "bold"), text_color=TEXT
        ).pack(anchor="w")
        ctk.CTkLabel(
            names,
            text=f"Version {APP_VERSION}  |  Educational edition  |  "
                 "Trace-driven branch prediction analysis",
            font=font(12), text_color=MUTED
        ).pack(anchor="w")

        self.button(
            banner, "Copy system info", self.copy_system_info, width=150
        ).pack(side="right", padx=18)

        # Tabs
        tabs = ctk.CTkTabview(
            page, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=BORDER,
            segmented_button_fg_color=NEUTRAL,
            segmented_button_unselected_color=NEUTRAL,
            segmented_button_unselected_hover_color=NEUTRAL_HOVER,
            segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER,
            text_color=("#0F172A", "#FFFFFF")
        )
        tabs.pack(fill="both", expand=True)

        def tab(name):
            body = ctk.CTkScrollableFrame(
                tabs.add(name), fg_color="transparent"
            )
            body.pack(fill="both", expand=True)
            return body

        overview = tab("Overview")
        self.about_section(overview, "Purpose", [
            ("What it does",
             "Replays a trace of branch, jump, call and return instructions "
             "and measures how well they are predicted."),
            ("Intended users",
             "Students and instructors of computer architecture."),
        ])
        self.about_section(overview, "Features", [
            ("Simulation", "Run and stop controls, editable traces, live log"),
            ("Analysis", "Metric dashboard, charts and run history"),
            ("Export", "PDF report, CSV data and 300 dpi chart images"),
            ("Interface", "Dark and light themes, adjustable zoom"),
        ])

        components = tab("Components")
        self.about_section(components, "Modelled hardware", [
            ("Branch Target Buffer",
             "Fully associative table of previously seen target addresses."),
            ("Two-bit predictor",
             "Saturating counter per conditional branch address."),
            ("Return Address Stack",
             "Fixed-size stack that predicts function return addresses."),
        ])
        self.about_section(components, "Current configuration",
                           engine_settings())

        formats = tab("Trace format")
        self.about_section(formats, "One instruction per line", [
            ("Conditional branch", "BRANCH  pc  target  TAKEN | NOT_TAKEN"),
            ("Jump", "JUMP  pc  target"),
            ("Function call", "CALL  pc  target"),
            ("Function return", "RETURN  address"),
        ])

        shortcuts = tab("Shortcuts")
        self.about_section(shortcuts, "Keyboard", [
            ("Ctrl + O", "Open a trace"),
            ("F5", "Run the simulation"),
            ("Esc", "Stop the simulation"),
            ("Ctrl + S", "Save the trace"),
            ("Ctrl + E", "Export the PDF report"),
            (f"Ctrl + 1 to {len(self.PAGES)}", "Switch pages"),
        ])

        system = tab("System")
        self.about_section(system, "Environment", self.system_info())

        ctk.CTkLabel(
            page,
            text="Prototype for educational use. It is a simplified model, "
                 "not a cycle-accurate processor simulator.",
            font=font(11), text_color=MUTED
        ).pack(anchor="w", pady=(8, 0))

    def panel(self, parent):
        return ctk.CTkFrame(
            parent, fg_color=CARD, corner_radius=12,
            border_width=1, border_color=BORDER
        )

    def about_section(self, parent, title, rows):
        """A heading followed by a two-column property table."""
        ctk.CTkLabel(
            parent, text=title, font=font(14, "bold"), text_color=ACCENT
        ).pack(anchor="w", padx=8, pady=(10, 4))

        table = ctk.CTkFrame(parent, fg_color="transparent")
        table.pack(fill="x", padx=8)
        table.grid_columnconfigure(1, weight=1)

        for row, (name, value) in enumerate(rows):
            background = FIELD if row % 2 == 0 else "transparent"
            ctk.CTkLabel(
                table, text=name, width=210, anchor="w", padx=10,
                font=font(13, "bold"), text_color=TEXT, fg_color=background,
                corner_radius=0
            ).grid(row=row, column=0, sticky="nsew")
            ctk.CTkLabel(
                table, text=value, anchor="w", justify="left", padx=10,
                wraplength=560, height=32, font=font(13), text_color=TEXT,
                fg_color=background, corner_radius=0
            ).grid(row=row, column=1, sticky="nsew")

    def system_info(self):
        return [
            ("Application version", APP_VERSION),
            ("Python", platform.python_version()),
            ("Operating system",
             f"{platform.system()} {platform.release()}"),
            ("Simulation engine",
             "Found" if SIMULATOR_FILE.exists() else "Not found"),
            ("Engine location", str(SIMULATOR_FILE)),
        ]

    def copy_system_info(self):
        self.clipboard_clear()
        self.clipboard_append("\n".join(
            f"{name}: {value}"
            for name, value in self.system_info() + engine_settings()
        ))
        self.set_status("System info copied", GOOD)

    # ---------------- NAVIGATION / THEME ----------------

    def show_page(self, name):
        self.pages[name].tkraise()
        for page, nav_button in self.nav_buttons.items():
            active = page == name
            nav_button.configure(
                fg_color=ACCENT if active else "transparent",
                text_color="#FFFFFF" if active else TEXT
            )

    def bind_shortcuts(self):
        shortcuts = {
            "<Control-o>": self.open_trace,
            "<Control-s>": self.save_trace,
            "<Control-e>": self.save_report,
            "<F5>": self.start_simulation,
            "<Escape>": self.stop_simulation,
        }

        for number, page in enumerate(self.PAGES, start=1):
            shortcuts[f"<Control-Key-{number}>"] = (
                lambda selected=page: self.show_page(selected)
            )

        for sequence, action in shortcuts.items():
            self.bind_all(
                sequence, lambda event, callback=action: callback()
            )

        self.editor.bind(
            "<Control-o>",
            lambda event: (self.open_trace(), "break")[1]
        )

    def toggle_theme(self):
        ctk.set_appearance_mode(
            "dark" if self.theme_switch.get() else "light"
        )
        self.apply_theme()

    def change_scale(self, choice):
        ctk.set_widget_scaling(int(choice.rstrip("%")) / 100)
        self.apply_theme()

    def apply_theme(self):
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        body_font = ("Segoe UI", -round(13 * scale))

        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Runs.Treeview",
            background=shade(FIELD),
            fieldbackground=shade(FIELD),
            foreground=shade(TEXT),
            rowheight=round(30 * scale),
            borderwidth=0,
            font=body_font
        )
        style.configure(
            "Runs.Treeview.Heading",
            background=shade(NEUTRAL),
            foreground=shade(TEXT),
            relief="flat",
            font=body_font + ("bold",)
        )
        style.map(
            "Runs.Treeview",
            background=[("selected", shade(ACCENT))],
            foreground=[("selected", "#FFFFFF")]
        )

        for chart in self.charts:
            chart.redraw()

    def set_status(self, text, colour):
        self.status_label.configure(
            text=f"● {text}", text_color=colour
        )

    # ---------------- TRACE FILES ----------------

    def open_trace(self):
        if self.process or not self.confirm_discard():
            return

        folder = TRACE_FOLDER if TRACE_FOLDER.exists() else PROJECT_FOLDER
        selected = filedialog.askopenfilename(
            title="Select branch trace",
            initialdir=folder,
            filetypes=[("Trace files", "*.txt")]
        )
        if selected:
            self.load_trace(Path(selected))

    def load_trace(self, path):
        if path.suffix.lower() != ".txt":
            messagebox.showerror(
                "Not a trace file",
                f"{path.name} is not a trace file.\n\nOpen a .txt trace "
                "from the test_traces folder. The simulator source file is "
                "used automatically and never needs to be opened."
            )
            return
        try:
            content = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Cannot open trace", str(error))
            return

        self.trace_file = path
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", content)
        self.editor.edit_reset()
        self.editor.edit_modified(False)

        line_count = sum(
            1 for line in content.splitlines() if line.strip()
        )
        self.trace_label.configure(
            text=f"{path.name}  ({line_count:,} lines)"
        )
        self.set_status("Trace loaded", ACCENT)

    def save_trace(self):
        if self.process:
            return False

        path = self.trace_file
        if path is None:
            selected = filedialog.asksaveasfilename(
                defaultextension=".txt",
                filetypes=[("Text files", "*.txt")]
            )
            if not selected:
                return False
            path = Path(selected)

        content = self.editor.get("1.0", "end-1c")
        if not self.write_file(path, content):
            return False

        self.load_trace(path)
        return True

    def confirm_discard(self):
        if not self.editor.edit_modified():
            return True

        answer = messagebox.askyesnocancel(
            "Unsaved changes",
            "Save the changes to the current trace?"
        )
        if answer is None:
            return False
        return self.save_trace() if answer else True

    # ---------------- SIMULATION ----------------

    def start_simulation(self):
        if self.process:
            return

        if self.editor.edit_modified():
            if not messagebox.askokcancel(
                "Unsaved changes", "Save the trace and run it?"
            ):
                return
            if not self.save_trace():
                return

        if self.trace_file is None or not self.trace_file.exists():
            messagebox.showerror(
                "Trace file missing", "Please open a valid trace file."
            )
            return

        if not SIMULATOR_FILE.exists():
            messagebox.showerror(
                "Simulator missing",
                "btb_ras_simulator.py could not be found in source_code."
            )
            return

        try:
            content = self.trace_file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Cannot read trace", str(error))
            return
        problem = validate_trace(content)
        if problem:
            self.set_status("Trace has errors", BAD)
            messagebox.showerror("Invalid trace", problem)
            return

        self.stdout_file = tempfile.TemporaryFile()
        self.stderr_file = tempfile.TemporaryFile()

        try:
            self.process = subprocess.Popen(
                [
                    sys.executable,
                    str(SIMULATOR_FILE),
                    str(self.trace_file)
                ],
                stdout=self.stdout_file,
                stderr=self.stderr_file,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"}
            )
        except OSError as error:
            self.stdout_file.close()
            self.stderr_file.close()
            messagebox.showerror(
                "Could not start simulator", str(error)
            )
            return

        self.started = time.monotonic()
        self.set_running(True)
        self.set_log("Running simulation...\n")
        self.set_status("Running", WARN)
        self.after(100, self.check_simulation)

    def check_simulation(self):
        if self.process is None:
            return

        elapsed = time.monotonic() - self.started
        if self.process.poll() is None:
            if elapsed > TIMEOUT_SECONDS:
                self.stop_simulation(
                    f"Timed out after {TIMEOUT_SECONDS} seconds"
                )
            else:
                self.after(100, self.check_simulation)
            return

        return_code = self.process.returncode
        output = self.read_temp(self.stdout_file)
        errors = self.read_temp(self.stderr_file)

        self.process = None
        self.set_running(False)

        if return_code != 0:
            self.set_log(f"{output}\nERROR:\n{errors}")
            self.set_status("Simulation failed", BAD)
            self.show_page("Simulator")
            lines = errors.strip().splitlines()
            messagebox.showerror(
                "Simulation failed",
                lines[-1] if lines else f"Exit code {return_code}"
            )
            return

        self.set_log(output)
        self.last_output = output
        self.metrics = parse_metrics(output)

        if not self.metrics:
            self.set_status(
                "Finished, but no metrics were recognised", WARN
            )
            self.show_page("Simulator")
            messagebox.showwarning(
                "No results",
                "The simulator ran but printed no performance report. Check "
                "the execution log, and check that btb_ras_simulator.py "
                "contains the simulator code and not the GUI code."
            )
        else:
            self.record_run(output, elapsed)
            self.set_status(f"Completed in {elapsed:.2f} s", GOOD)

        self.update_results()
        if self.metrics:
            self.show_page("Dashboard")

    def stop_simulation(self, reason="Simulation stopped"):
        if self.process is None:
            return

        self.process.kill()
        self.process.wait()
        self.stdout_file.close()
        self.stderr_file.close()
        self.process = None
        self.set_running(False)
        self.set_log(reason + "\n")
        self.set_status(reason, BAD)

    @staticmethod
    def read_temp(handle):
        handle.seek(0)
        text = handle.read().decode("utf-8", errors="replace")
        handle.close()
        return text.replace("\r\n", "\n")

    def set_running(self, running):
        self.run_button.configure(
            state="disabled" if running else "normal"
        )
        self.stop_button.configure(
            state="normal" if running else "disabled"
        )

        if running:
            self.progress.pack(side="right", padx=10, pady=10)
            self.progress.start()
        else:
            self.progress.stop()
            self.progress.pack_forget()

    def set_log(self, text):
        self.output_box.configure(state="normal")
        self.output_box.delete("1.0", "end")
        self.output_box.insert("1.0", text)
        self.output_box.configure(state="disabled")

    def clear_output(self):
        if not self.process:
            self.set_log("")

    # ---------------- RESULTS ----------------

    def record_run(self, output, elapsed=0.0):
        try:
            trace_lines = [
                line.rstrip() for line in
                self.trace_file.read_text(
                    encoding="utf-8-sig"
                ).splitlines()
                if line.strip()
            ]
        except (OSError, UnicodeError):
            trace_lines = []

        now = datetime.now()
        run = {
            "number": len(self.history) + 1,
            "time": now.strftime("%H:%M:%S"),
            "timestamp": now,
            "trace": self.trace_file.name,
            "trace_path": str(self.trace_file),
            "trace_lines": len(trace_lines),
            "trace_excerpt": "\n".join(trace_lines[:25]),
            "elapsed": elapsed,
            "metrics": dict(self.metrics),
            "output": output
        }
        self.history.append(run)
        self.current_run = run

        values = [run["number"], run["time"], run["trace"]]
        values += [
            format_metric(self.metrics, key, percentage)
            for key, _, percentage in METRICS
        ]
        self.table.insert(
            "", "end", iid=str(run["number"]), values=values
        )

    def reload_run(self, _event=None):
        selected = self.table.selection()
        if self.process or not selected:
            return

        run = self.history[int(selected[0]) - 1]
        self.current_run = run
        self.metrics = dict(run["metrics"])
        self.last_output = run["output"]
        self.set_log(run["output"])
        self.update_results()
        self.set_status(
            f"Showing run {run['number']}: {run['trace']}", ACCENT
        )
        self.show_page("Dashboard")

    def update_results(self):
        for key, _, percentage in METRICS:
            self.metric_labels[key].configure(
                text=format_metric(self.metrics, key, percentage)
            )

        self.plot_available(
            self.outcome_chart,
            [("correct", "Correct"), ("mispredictions", "Mispredicted")]
        )
        self.plot_available(
            self.btb_chart,
            [("hits", "Hits"), ("misses", "Misses")]
        )
        self.plot_available(
            self.accuracy_chart,
            [
                ("accuracy", "Overall"),
                ("direction", "Direction"),
                ("ras", "RAS")
            ],
            percentage=True
        )

        runs = [
            run for run in self.history
            if "accuracy" in run["metrics"]
        ]
        self.trend_chart.plot(
            [str(run["number"]) for run in runs],
            [run["metrics"]["accuracy"] for run in runs],
            percentage=True,
            kind="line"
        )

    def plot_available(self, chart, fields, percentage=False):
        present = [
            (key, label) for key, label in fields
            if key in self.metrics
        ]
        chart.plot(
            [label for _, label in present],
            [self.metrics[key] for key, _ in present],
            percentage=percentage
        )

    # ---------------- EXPORT ----------------

    @staticmethod
    def write_file(path, content):
        try:
            Path(path).write_text(content, encoding="utf-8")
            return True
        except OSError as error:
            messagebox.showerror("Could not save", str(error))
            return False

    def save_report(self):
        """Export a structured PDF report for the run currently shown."""
        if self.process:
            return

        if self.current_run is None:
            messagebox.showinfo(
                "Nothing to save", "Run a simulation first."
            )
            return

        run = self.current_run
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        path = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            initialfile=f"BTB_RAS_Report_Run{run['number']}_{stamp}.pdf",
            filetypes=[("PDF documents", "*.pdf")]
        )
        if not path:
            return

        self.set_status("Generating PDF report...", WARN)
        self.update_idletasks()

        try:
            ReportBuilder(run, self.history).build(path)
        except Exception as error:
            self.set_status("Report failed", BAD)
            messagebox.showerror("Could not create report", str(error))
            return

        self.set_status("PDF report saved", GOOD)
        if messagebox.askyesno(
            "Report saved", "The PDF report was saved.\n\nOpen it now?"
        ):
            open_file(path)

    def export_csv(self):
        if not self.history:
            messagebox.showinfo(
                "Nothing to export", "Run a simulation first."
            )
            return

        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile="simulation_runs.csv",
            filetypes=[("CSV files", "*.csv")]
        )
        if not path:
            return

        try:
            with open(
                path, "w", newline="", encoding="utf-8"
            ) as handle:
                writer = csv.writer(handle)
                writer.writerow(
                    ["Run", "Time", "Trace"]
                    + [title for _, title, _ in METRICS]
                )

                for run in self.history:
                    writer.writerow(
                        [run["number"], run["time"], run["trace"]]
                        + [
                            run["metrics"].get(key, "")
                            for key, _, _ in METRICS
                        ]
                    )
        except OSError as error:
            messagebox.showerror("Could not export", str(error))
            return

        self.set_status("CSV exported", GOOD)

    def save_charts(self):
        if not self.metrics:
            messagebox.showinfo(
                "Nothing to save", "Run a simulation first."
            )
            return

        folder = filedialog.askdirectory(
            title="Folder for chart images"
        )
        if not folder:
            return

        names = [
            "prediction_results",
            "btb_performance",
            "accuracy_comparison",
            "accuracy_trend"
        ]

        try:
            for chart, name in zip(self.charts, names):
                chart.figure.savefig(
                    Path(folder) / f"{name}.png",
                    dpi=300,
                    facecolor=chart.figure.get_facecolor()
                )
        except OSError as error:
            messagebox.showerror("Could not save", str(error))
            return

        self.set_status("Charts saved at 300 dpi", GOOD)

    def close(self):
        if not self.confirm_discard():
            return
        self.stop_simulation()
        self.destroy()


# ---------------- START APPLICATION ----------------

if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    app = SimulatorApp()
    app.mainloop()
