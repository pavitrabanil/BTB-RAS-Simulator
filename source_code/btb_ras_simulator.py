from collections import OrderedDict
from pathlib import Path
import sys


# ---------------- CONFIGURATION ----------------

BTB_CAPACITY = 4
RAS_CAPACITY = 4
REPLACEMENT_POLICY = "LRU"  # LRU or FIFO
MISPREDICTION_PENALTY = 5


# ---------------- BTB ----------------

class BTB:

    def __init__(self, capacity, policy):
        self.capacity = capacity
        self.policy = policy.upper()
        self.entries = OrderedDict()
        self.hits = 0
        self.misses = 0

    def lookup(self, pc):
        if pc in self.entries:
            self.hits += 1

            if self.policy == "LRU":
                self.entries.move_to_end(pc)

            return True, self.entries[pc]

        self.misses += 1
        return False, None

    def update(self, pc, target):
        if pc in self.entries:
            self.entries[pc] = target

            if self.policy == "LRU":
                self.entries.move_to_end(pc)

        else:
            if len(self.entries) >= self.capacity:
                self.entries.popitem(last=False)

            self.entries[pc] = target


# ---------------- TWO-BIT PREDICTOR ----------------

class TwoBitPredictor:

    def __init__(self):
        self.counters = {}
        self.correct = 0
        self.total = 0

    def predict(self, pc):
        # 0 and 1 = Not Taken
        # 2 and 3 = Taken

        counter = self.counters.get(pc, 1)
        return counter >= 2

    def update(self, pc, actual_taken):
        counter = self.counters.get(pc, 1)

        prediction = counter >= 2

        self.total += 1

        if prediction == actual_taken:
            self.correct += 1

        if actual_taken:
            counter = min(3, counter + 1)
        else:
            counter = max(0, counter - 1)

        self.counters[pc] = counter


# ---------------- RETURN ADDRESS STACK ----------------

class ReturnAddressStack:

    def __init__(self, capacity):
        self.capacity = capacity
        self.stack = []
        self.overflows = 0
        self.underflows = 0
        self.correct = 0
        self.total = 0

    def push(self, address):
        if len(self.stack) >= self.capacity:
            self.stack.pop(0)
            self.overflows += 1

        self.stack.append(address)

    def pop(self, actual_target):
        self.total += 1

        if not self.stack:
            self.underflows += 1
            return None

        predicted_target = self.stack.pop()

        if predicted_target == actual_target:
            self.correct += 1

        return predicted_target


# ---------------- MAIN SIMULATOR ----------------

def run_simulation(trace_file):

    btb = BTB(BTB_CAPACITY, REPLACEMENT_POLICY)
    predictor = TwoBitPredictor()
    ras = ReturnAddressStack(RAS_CAPACITY)

    total_predictions = 0
    correct_predictions = 0

    target_checks = 0
    correct_targets = 0

    print("\n========== BTB AND RAS SIMULATOR ==========\n")

    with open(trace_file, "r") as file:

        for line_number, line in enumerate(file, start=1):

            parts = line.split()

            if not parts:
                continue

            instruction = parts[0].upper()

            if instruction == "BRANCH":

                pc = int(parts[1])
                target = int(parts[2])
                actual_taken = parts[3].upper() == "TAKEN"

                direction_prediction = predictor.predict(pc)

                hit, predicted_target = btb.lookup(pc)

                actual_next = target if actual_taken else pc + 4

                if direction_prediction:
                    predicted_next = predicted_target if hit else None
                else:
                    predicted_next = pc + 4

                correct = predicted_next == actual_next

                total_predictions += 1

                if correct:
                    correct_predictions += 1

                if actual_taken:
                    target_checks += 1

                    if hit and predicted_target == target:
                        correct_targets += 1

                predictor.update(pc, actual_taken)
                btb.update(pc, target)

                print(
                    f"BRANCH PC={pc} | "
                    f"Direction={'TAKEN' if direction_prediction else 'NOT_TAKEN'} | "
                    f"BTB={'HIT' if hit else 'MISS'} | "
                    f"Actual={'TAKEN' if actual_taken else 'NOT_TAKEN'} | "
                    f"{'CORRECT' if correct else 'MISPREDICTED'}"
                )

            elif instruction in ("JUMP", "CALL"):

                pc = int(parts[1])
                target = int(parts[2])

                hit, predicted_target = btb.lookup(pc)

                correct = hit and predicted_target == target

                total_predictions += 1

                if correct:
                    correct_predictions += 1

                target_checks += 1

                if correct:
                    correct_targets += 1

                btb.update(pc, target)

                if instruction == "CALL":
                    ras.push(pc + 4)

                print(
                    f"{instruction} PC={pc} | "
                    f"BTB={'HIT' if hit else 'MISS'} | "
                    f"Actual Target={target} | "
                    f"{'CORRECT' if correct else 'MISPREDICTED'}"
                )

            elif instruction == "RETURN":

                actual_target = int(parts[1])

                predicted_target = ras.pop(actual_target)

                correct = predicted_target == actual_target

                total_predictions += 1

                if correct:
                    correct_predictions += 1

                print(
                    f"RETURN | "
                    f"Predicted Target={predicted_target} | "
                    f"Actual Target={actual_target} | "
                    f"{'CORRECT' if correct else 'MISPREDICTED'}"
                )

            else:
                raise ValueError(
                    f"Unknown instruction on line {line_number}: {instruction}"
                )

    # ---------------- PERFORMANCE REPORT ----------------

    accuracy = (
        correct_predictions / total_predictions * 100
        if total_predictions else 0
    )

    direction_accuracy = (
        predictor.correct / predictor.total * 100
        if predictor.total else 0
    )

    target_accuracy = (
        correct_targets / target_checks * 100
        if target_checks else 0
    )

    ras_accuracy = (
        ras.correct / ras.total * 100
        if ras.total else 0
    )

    mispredictions = total_predictions - correct_predictions
    estimated_penalty = mispredictions * MISPREDICTION_PENALTY

    print("\n========== PERFORMANCE REPORT ==========")

    print(f"Total Predictions: {total_predictions}")
    print(f"Correct Predictions: {correct_predictions}")
    print(f"Mispredictions: {mispredictions}")
    print(f"Overall Prediction Accuracy: {accuracy:.2f}%")

    print("\n--- BTB ---")
    print(f"BTB Hits: {btb.hits}")
    print(f"BTB Misses: {btb.misses}")
    print(f"Target Accuracy: {target_accuracy:.2f}%")

    print("\n--- TWO-BIT PREDICTOR ---")
    print(f"Direction Accuracy: {direction_accuracy:.2f}%")

    print("\n--- RAS ---")
    print(f"RAS Accuracy: {ras_accuracy:.2f}%")
    print(f"RAS Overflows: {ras.overflows}")
    print(f"RAS Underflows: {ras.underflows}")

    print("\n--- PERFORMANCE ---")
    print(f"Estimated Misprediction Penalty: {estimated_penalty} cycles")

    print("\n=========================================")


# ---------------- PROGRAM ENTRY POINT ----------------

if __name__ == "__main__":

    if len(sys.argv) > 1:
        trace_path = Path(sys.argv[1])
    else:
        project_folder = Path(__file__).resolve().parent.parent
        trace_path = project_folder / "test_traces" / "sample_trace.txt"

    if not trace_path.exists():
        print("ERROR: Trace file not found:", trace_path)
    else:
        run_simulation(trace_path)
