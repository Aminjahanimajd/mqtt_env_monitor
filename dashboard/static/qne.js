// Local projection of QNE-ADK results/processed.json. Never transmit or display raw output.
function summarizeQne(data) {
  const valid = value => value !== null && typeof value === "object" && !Array.isArray(value);
  if (!valid(data) || !Array.isArray(data.round_result) ||
      !Number.isSafeInteger(data.round_number) || data.round_number < 1 ||
      typeof data.round_set !== "string" || !data.round_result.length ||
      data.round_result.length > 10000) throw Error("Unsupported results");
  const values = [];
  let nodes = 0;
  for (const row of data.round_result) {
    if (!valid(row) || !Object.keys(row).length || !Object.values(row).every(valid))
      throw Error("Invalid round");
    nodes += Object.keys(row).length;
    const receiver = row.app_receiver;
    if (receiver && Object.hasOwn(receiver, "fidelity")) {
      const f = receiver.fidelity;
      if (!Number.isFinite(f) || f < 0 || f > 1) throw Error("Invalid fidelity");
      values.push(f);
    }
  }
  return {
    source: "QNE simulation · imported file",
    round_number: data.round_number, results: data.round_result.length, role_outputs: nodes,
    fidelity_count: values.length,
    mean_receiver_fidelity: values.length ? values.reduce((a,b) => a+b, 0) / values.length : null
  };
}

const input = document.getElementById("qne-file");
const message = document.getElementById("qne-result");
const save = document.getElementById("qne-save");
let summary = null;
input.addEventListener("change", async () => {
  const file = input.files[0];
  save.hidden = true;
  summary = null;
  message.textContent = "";
  if (!file) return;
  try {
    if (file.size > 4 * 1024 * 1024) throw Error("File too large");
    const result = summarizeQne(JSON.parse(await file.text()));
    if (input.files[0] !== file) return;
    summary = result;
    message.textContent = "Simulation · " + result.results + " round results · " + result.role_outputs +
      " role outputs. " + (result.fidelity_count ? "Mean receiver fidelity " +
      result.mean_receiver_fidelity.toFixed(4) + " across " + result.fidelity_count + " values." :
      "No receiver fidelity reported.");
    save.hidden = false;
  } catch {
    if (input.files[0] === file)
      message.textContent = "Choose a QNE processed.json file up to 4 MiB with valid round results.";
  }
});
save.addEventListener("click", () => {
  if (!summary) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(summary,null,2)], {type:"application/json"}));
  const link = document.createElement("a");
  link.download = "qne-simulation-summary.json";
  link.href = url;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
