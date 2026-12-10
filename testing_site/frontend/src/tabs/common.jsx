import { useEffect, useState } from "react";

// Pick one document of the run; remembers the choice per tab while mounted.
export function useDocPicker(result) {
  const docs = result?.documents || [];
  const [id, setId] = useState(docs[0]?.document_id);
  useEffect(() => {
    if (!docs.some((d) => d.document_id === id)) setId(docs[0]?.document_id);
  }, [result]); // eslint-disable-line react-hooks/exhaustive-deps
  const doc = docs.find((d) => d.document_id === id) || docs[0];
  const picker = docs.length > 1 && (
    <div className="subtabs">
      {docs.map((d) => (
        <button key={d.document_id} className={`btn small ${d.document_id === doc?.document_id ? "on" : ""}`}
                onClick={() => setId(d.document_id)}>
          {d.filename}
        </button>
      ))}
    </div>
  );
  return [doc, picker];
}

export function Explain({ children }) {
  return <p className="explain">{children}</p>;
}
