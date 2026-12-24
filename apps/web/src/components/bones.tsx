/** The shape of a page while it loads, on the final page's lines so nothing
 *  moves when it arrives. */

function Bone({ width, height = 12 }: { width: number | string; height?: number }) {
  return <span className="bone" style={{ width, height }} />;
}

export function ListBones({ rows = 5 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading">
      <header className="head">
        <div style={{ flex: 1 }}>
          <Bone width="min(420px, 80%)" height={42} />
          <div style={{ marginTop: 20 }}>
            <Bone width="min(300px, 60%)" />
          </div>
        </div>
      </header>
      <div className="group">
        <Bone width={90} />
      </div>
      {Array.from({ length: rows }, (_, i) => (
        <div className="line" key={i}>
          <i className="mark" />
          <strong>
            <Bone width="70%" />
          </strong>
          <span className="what">
            <Bone width={`${64 - i * 7}%`} />
          </span>
        </div>
      ))}
    </div>
  );
}

export function LetterBones() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <div className="back">
        <Bone width={90} />
      </div>
      <Bone width="min(320px, 70%)" height={42} />
      <div style={{ marginTop: 20 }}>
        <Bone width="min(260px, 60%)" />
      </div>
      <div className="two" style={{ marginTop: 90 }}>
        <div className="letter">
          <div className="letter-to">
            <Bone width={80} height={24} />
          </div>
          <div className="letter-text" style={{ display: "grid", gap: 16 }}>
            {["30%", "92%", "84%", "88%", "40%"].map((width, i) => (
              <Bone key={i} width={width} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function SettingsBones() {
  return (
    <div aria-busy="true" aria-label="Loading">
      <header className="head">
        <div style={{ flex: 1 }}>
          <Bone width="min(220px, 60%)" height={42} />
          <div style={{ marginTop: 20 }}>
            <Bone width="min(240px, 60%)" />
          </div>
        </div>
      </header>
      {[5, 1, 1, 1].map((rows, i) => (
        <div className="set" key={i}>
          <div>
            <Bone width={90} />
          </div>
          <div className="fields">
            {Array.from({ length: rows * 2 }, (_, j) => (
              <Bone key={j} width="100%" height={44} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
