
#!/usr/bin/env python3

import re
import sys
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter


def read_file(path):
    path = Path(path)
    return path.read_text(errors="replace") if path.exists() else ""


def extract(pattern, text, default=None, flags=0):
    match = re.search(pattern, text, flags)
    return match.group(1) if match else default


def parse_experiment(name, directory):
    directory = Path(directory)

    # Locate reports
    sim_file = directory / (
        "sta-power-vcd/verilator-netlist-rv32i-branch.hex.log"
    )
    timing_file = directory / "sta-timing/netlist-min-clock.rpt"
    synth_file = directory / "synth/stdout.log"
    power_file = directory / "sta-power-statistical/netlist.rpt"
    vcd_power_file = directory / (
        "sta-power-vcd/netlist-rv32i-branch.hex.rpt"
    )

    sim = read_file(sim_file)
    timing = read_file(timing_file)
    synth = read_file(synth_file)
    power = read_file(power_file)
    vcd_power = read_file(vcd_power_file)

    # Simulation
    result = extract(r"TEST_RESULT\s+(PASS|FAIL)", sim, "NOT FOUND")
    cycles = extract(r"TEST_RESULT\s+\w+\s+cycles=(\d+)", sim)
    cycles = int(cycles) if cycles else None

    # Timing: report is in nanoseconds
    period = extract(r"^\s*([0-9.]+)\s*$", timing, flags=re.MULTILINE)
    period = float(period) if period else None
    frequency = 1000 / period if period else None

    # Synthesis area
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

    # Statistical power report: values are in Watts
    power_rows = {}

    for line in power.splitlines():
        match = re.match(
            r"^\s*(Sequential|Combinational|Clock|Macro|Pad|Total)"
            r"\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)"
            r"\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)",
            line
        )
        if match:
            label = match.group(1)
            power_rows[label] = {
                "Internal": float(match.group(2)) * 1000,
                "Switching": float(match.group(3)) * 1000,
                "Leakage": float(match.group(4)) * 1000,
                "Total": float(match.group(5)) * 1000,
            }

    total_power = power_rows.get("Total", {}).get("Total")
    internal_power = power_rows.get("Total", {}).get("Internal")
    switching_power = power_rows.get("Total", {}).get("Switching")
    leakage_power = power_rows.get("Total", {}).get("Leakage")

    # Experiment metadata
    return {
        "name": name,
        "result": result,
        "cycles": cycles,
        "period": period,
        "frequency": frequency,
        "chip_area": chip_area,
        "abc_area": abc_area,
        "internal": internal_power,
        "switching": switching_power,
        "leakage": leakage_power,
        "total_power": total_power,
        "power_rows": power_rows,
        "directory": directory,
        "vcd_power_available": bool(vcd_power.strip()),
    }


def style_sheet(ws):
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions

    header_fill = PatternFill(
        "solid", fgColor="17365D"
    )
    header_font = Font(
        color="FFFFFF", bold=True
    )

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
        ].width = min(max_length + 4, 42)

    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="center")


def generate_excel(experiments, output):
    wb = Workbook()

    # Summary sheet
    ws = wb.active
    ws.title = "Summary"

    headers = [
        "Experiment",
        "Simulation",
        "Cycles",
        "Clock Period (ns)",
        "Max Frequency (MHz)",
        "Chip Area (um^2)",
        "ABC Area",
        "Internal Power (mW)",
        "Switching Power (mW)",
        "Leakage Power (mW)",
        "Total Power (mW)",
    ]
    ws.append(headers)

    for exp in experiments:
        ws.append([
            exp["name"],
            exp["result"],
            exp["cycles"],
            exp["period"],
            exp["frequency"],
            exp["chip_area"],
            exp["abc_area"],
            exp["internal"],
            exp["switching"],
            exp["leakage"],
            exp["total_power"],
        ])

    style_sheet(ws)

    # Power breakdown sheet
    ws = wb.create_sheet("Power Breakdown")
    ws.append([
        "Experiment",
        "Component",
        "Internal (mW)",
        "Switching (mW)",
        "Leakage (mW)",
        "Total (mW)",
    ])

    for exp in experiments:
        for component, values in exp["power_rows"].items():
            ws.append([
                exp["name"],
                component,
                values["Internal"],
                values["Switching"],
                values["Leakage"],
                values["Total"],
            ])

    style_sheet(ws)

    # Report inventory sheet
    ws = wb.create_sheet("Report Inventory")
    ws.append([
        "Experiment",
        "Report File",
        "Size (bytes)",
        "Available",
    ])

    for exp in experiments:
        for file in sorted(exp["directory"].rglob("*")):
            if file.is_file():
                ws.append([
                    exp["name"],
                    str(file.relative_to(exp["directory"])),
                    file.stat().st_size,
                    "Yes",
                ])

    style_sheet(ws)

    # Number formatting
    for row in ws.iter_rows(min_row=2):
        pass

    summary = wb["Summary"]
    for row in summary.iter_rows(min_row=2):
        for cell in row[3:]:
            cell.number_format = "0.000000"

    power_ws = wb["Power Breakdown"]
    for row in power_ws.iter_rows(min_row=2):
        for cell in row[2:]:
            cell.number_format = "0.000000"

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output)

    print(f"\nExcel report created: {output.resolve()}")
    print(f"Experiments included: {len(experiments)}")


if __name__ == "__main__":
    directory = (
        sys.argv[1] if len(sys.argv) > 1
        else "results/baseline"
    )

    name = (
        sys.argv[2] if len(sys.argv) > 2
        else "Original CPU - Baseline"
    )

    experiment = parse_experiment(name, directory)

    print("\nExtracted baseline results:")
    for key in [
        "result", "cycles", "period", "frequency",
        "chip_area", "abc_area", "total_power"
    ]:
        print(f"{key}: {experiment[key]}")

    generate_excel(
        [experiment],
        "results/baseline/experiment_results.xlsx"
    )
