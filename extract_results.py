
#!/usr/bin/env python3

import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter


ROOT = Path(__file__).resolve().parent
BENCHMARK = "branch_prediction.hex"

EXPERIMENTS = [
    ("Baseline", "build-baseline"),
    ("Always Not Taken (ANT)", "build-ant"),
    ("Always Taken (AT)", "build-at"),
    ("Backward Taken, Forward Not Taken (BTFN)", "build-btfn"),
    ("1-bit Dynamic Predictor", "build-1bit"),
    ("2-bit Dynamic Predictor", "build-2bit"),
]


def read_file(path):
    path = Path(path)
    return path.read_text(errors="replace") if path.exists() else ""


def extract(pattern, content, default=None, flags=0):
    match = re.search(pattern, content, flags)
    return match.group(1) if match else default


def parse_power(content):
    rows = {}

    pattern = (
        r"^\s*(Sequential|Combinational|Clock|Macro|Pad|Total)"
        r"\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)"
        r"\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)"
    )

    for line in content.splitlines():
        match = re.match(pattern, line)

        if match:
            rows[match.group(1)] = {
                "Internal": float(match.group(2)) * 1000,
                "Switching": float(match.group(3)) * 1000,
                "Leakage": float(match.group(4)) * 1000,
                "Total": float(match.group(5)) * 1000,
            }

    return rows


def parse_experiment(name, build_directory):
    directory = ROOT / build_directory / (
        "rv32i-three-stage-cpu/sky130"
    )

    sim_file = directory / (
        f"sta-power-vcd/verilator-netlist-{BENCHMARK}.log"
    )
    timing_file = directory / "sta-timing/netlist-min-clock.rpt"
    synth_file = directory / "synth/stdout.log"
    statistical_file = directory / (
        "sta-power-statistical/netlist.rpt"
    )
    vcd_file = directory / (
        f"sta-power-vcd/netlist-{BENCHMARK}.rpt"
    )

    sim = read_file(sim_file)
    timing = read_file(timing_file)
    synth = read_file(synth_file)
    statistical = read_file(statistical_file)
    vcd = read_file(vcd_file)

    result = extract(
        r"TEST_RESULT\s+(PASS|FAIL)", sim, "NOT FOUND"
    )

    cycles = extract(
        r"TEST_RESULT\s+\w+\s+cycles=(\d+)", sim
    )
    cycles = int(cycles) if cycles else None

    period = extract(
        r"^\s*([0-9.]+)\s*$",
        timing,
        flags=re.MULTILINE
    )
    period = float(period) if period else None
    frequency = 1000 / period if period else None

    chip_area = extract(
        r"Chip area for module .*?:\s*([0-9.]+)",
        synth
    )
    chip_area = float(chip_area) if chip_area else None

    abc_area = extract(
        r"ABC:.*?Area\s*=\s*([0-9.]+)",
        synth
    )
    abc_area = float(abc_area) if abc_area else None

    statistical_rows = parse_power(statistical)
    vcd_rows = parse_power(vcd)

    statistical_total = statistical_rows.get("Total", {})
    vcd_total = vcd_rows.get("Total", {})

    return {
        "name": name,
        "directory": directory,
        "result": result,
        "cycles": cycles,
        "period": period,
        "frequency": frequency,
        "chip_area": chip_area,
        "abc_area": abc_area,
        "statistical_rows": statistical_rows,
        "vcd_rows": vcd_rows,
        "statistical_power": statistical_total.get("Total"),
        "vcd_power": vcd_total.get("Total"),
        "vcd_available": bool(vcd.strip()),
        "sim_log_available": bool(sim.strip()),
    }


def percent_change(value, baseline):
    if value is None or baseline is None or baseline == 0:
        return None
    return (value - baseline) / baseline * 100


def cycle_improvement(value, baseline):
    if value is None or baseline is None or baseline == 0:
        return None
    return (baseline - value) / baseline * 100


def style_sheet(ws):
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    header_fill = PatternFill("solid", fgColor="17365D")
    header_font = Font(color="FFFFFF", bold=True)

    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for column in ws.columns:
        max_length = max(
            len(str(cell.value or "")) for cell in column
        )
        ws.column_dimensions[
            get_column_letter(column[0].column)
        ].width = min(max_length + 3, 45)

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="center")


def generate_excel(experiments, output):
    wb = Workbook()

    baseline = experiments[0]

    # --------------------------------------------------
    # Sheet 1: Main summary and percentage comparisons
    # --------------------------------------------------

    ws = wb.active
    ws.title = "Summary"

    ws.append([
        "Architecture",
        "Simulation",
        "Cycles",
        "Cycle Improvement (%)",
        "Clock Period (ns)",
        "Max Frequency (MHz)",
        "Chip Area (um^2)",
        "Area Change (%)",
        "ABC Area",
        "Statistical Power (mW)",
        "Statistical Power Change (%)",
        "VCD Power (mW)",
        "VCD Power Change (%)",
    ])

    for exp in experiments:
        ws.append([
            exp["name"],
            exp["result"],
            exp["cycles"],
            cycle_improvement(
                exp["cycles"], baseline["cycles"]
            ),
            exp["period"],
            exp["frequency"],
            exp["chip_area"],
            percent_change(
                exp["chip_area"], baseline["chip_area"]
            ),
            exp["abc_area"],
            exp["statistical_power"],
            percent_change(
                exp["statistical_power"],
                baseline["statistical_power"]
            ),
            exp["vcd_power"],
            percent_change(
                exp["vcd_power"], baseline["vcd_power"]
            ),
        ])

    style_sheet(ws)

    for row in ws.iter_rows(min_row=2):
        for index in [3, 4, 5, 6, 7, 8, 9, 10, 11, 12]:
            row[index].number_format = "0.000"

    # --------------------------------------------------
    # Sheet 2: Statistical power breakdown
    # --------------------------------------------------

    ws = wb.create_sheet("Statistical Power")

    ws.append([
        "Architecture",
        "Component",
        "Internal (mW)",
        "Switching (mW)",
        "Leakage (mW)",
        "Total (mW)",
    ])

    for exp in experiments:
        for component, values in exp["statistical_rows"].items():
            ws.append([
                exp["name"],
                component,
                values["Internal"],
                values["Switching"],
                values["Leakage"],
                values["Total"],
            ])

    style_sheet(ws)

    # --------------------------------------------------
    # Sheet 3: Benchmark-specific VCD power breakdown
    # --------------------------------------------------

    ws = wb.create_sheet("VCD Power")

    ws.append([
        "Architecture",
        "Component",
        "Internal (mW)",
        "Switching (mW)",
        "Leakage (mW)",
        "Total (mW)",
    ])

    for exp in experiments:
        for component, values in exp["vcd_rows"].items():
            ws.append([
                exp["name"],
                component,
                values["Internal"],
                values["Switching"],
                values["Leakage"],
                values["Total"],
            ])

    style_sheet(ws)

    # --------------------------------------------------
    # Sheet 4: Report availability
    # --------------------------------------------------

    ws = wb.create_sheet("Report Inventory")

    ws.append([
        "Architecture",
        "Report",
        "Available",
        "Size (bytes)",
    ])

    for exp in experiments:
        directory = exp["directory"]

        reports = [
            "sta-power-vcd/verilator-netlist-" + BENCHMARK + ".log",
            "sta-power-vcd/netlist-" + BENCHMARK + ".rpt",
            "sta-power-vcd/netlist-" + BENCHMARK + ".vcd",
            "sta-timing/netlist-min-clock.rpt",
            "synth/stdout.log",
            "sta-power-statistical/netlist.rpt",
        ]

        for relative in reports:
            path = directory / relative

            ws.append([
                exp["name"],
                relative,
                "Yes" if path.is_file() else "No",
                path.stat().st_size if path.is_file() else None,
            ])

    style_sheet(ws)

    # --------------------------------------------------
    # Save
    # --------------------------------------------------

    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)

    print("\nExcel report created:", output)
    print("Experiments included:", len(experiments))


if __name__ == "__main__":

    experiments = []

    for name, directory in EXPERIMENTS:
        exp = parse_experiment(name, directory)
        experiments.append(exp)

        print(f"\n{name}")
        print("  Simulation:", exp["result"])
        print("  Cycles:", exp["cycles"])
        print("  Period:", exp["period"])
        print("  Frequency:", exp["frequency"])
        print("  Chip area:", exp["chip_area"])
        print("  Statistical power:", exp["statistical_power"])
        print("  VCD power:", exp["vcd_power"])

    output = ROOT / "results/branch_prediction_results.xlsx"
    generate_excel(experiments, output)
