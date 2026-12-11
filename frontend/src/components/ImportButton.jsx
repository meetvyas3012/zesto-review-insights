import { useRef, useState } from "react";
import { api } from "../api.js";

export default function ImportButton({ onDone, big }) {
  const input = useRef(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  const upload = async (file) => {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const r = await api.importCsv(file);
      setMessage(`Imported ${r.imported} reviews${r.skipped_duplicates ? ` (${r.skipped_duplicates} duplicates skipped)` : ""}.`);
      onDone();
    } catch (e) {
      setMessage(e.message);
    } finally {
      setBusy(false);
      input.current.value = "";
    }
  };

  return (
    <span className="import">
      <input ref={input} type="file" accept=".csv,text/csv" hidden onChange={(e) => upload(e.target.files[0])} />
      <button className={big ? "primary big" : "secondary"} disabled={busy} onClick={() => input.current.click()}>
        {busy ? "Uploading…" : "Import CSV"}
      </button>
      {message && <span className="import-msg">{message}</span>}
    </span>
  );
}
