# BTB and RAS Simulator

## Project Overview
The **Branch Target Buffer (BTB) and Return Address Stack (RAS) Simulator** is a Python-based computer architecture simulation project developed to demonstrate and analyse branch prediction mechanisms in pipelined processors.

The simulator integrates a four-entry fully associative Branch Target Buffer with Least Recently Used (LRU) replacement, a two-bit saturating counter branch predictor, and a four-entry Return Address Stack.

It processes instruction traces containing BRANCH, JUMP, CALL and RETURN operations and evaluates prediction performance through a graphical interface.

## Features
- Four-entry fully associative BTB.
- LRU replacement policy.
- Two-bit saturating counter direction predictor.
- Four-entry Return Address Stack.
- CALL and RETURN handling.
- RAS overflow and underflow detection.
- Prediction accuracy and performance analysis.
- Graphical interface using CustomTkinter.
- Performance charts using Matplotlib.
- CSV results export.
- PDF report generation.
- Simulation history and execution logs.

## Technologies Used
- Python 3.13
- CustomTkinter
- Matplotlib
- ReportLab

## Project Structure
- `source_code/` – Simulation engine and GUI.
- `test_traces/` – Sample instruction traces.
- `results/` – CSV logs and generated PDF reports.
- `screenshots/` – Application screenshots.
- `diagrams/` – System architecture and flowcharts.

## Installation

Install the required Python libraries:

```bash
pip install customtkinter matplotlib reportlab
```

## Running the Application

Run the graphical interface from the project directory:

```bash
python source_code/main.py
```

## Simulation Results

The simulator was evaluated using two instruction traces:

- **Sample Trace:** 33.33% overall prediction accuracy.
- **RAS Test Trace:** 40.00% overall prediction accuracy and 80.00% RAS accuracy.

The results demonstrate the interaction between branch direction prediction, target prediction and return address prediction.

## Project Objective
To understand, implement and evaluate the working principles of BTB and RAS mechanisms and analyse their contribution to processor branch prediction performance.

## Author

**Pavitra B. Anil**  
MSc Digital Forensics and Information Security  
Jain (Deemed-to-be University)

*Computer Architecture – Internal Assessment Project* 
