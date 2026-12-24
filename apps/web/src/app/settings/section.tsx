/** One part of settings: its name and what it is for on the left, the controls
 *  on the right. */
export function Section({
  id,
  title,
  about,
  children,
}: {
  id: string;
  title: string;
  about?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="set" id={id} aria-labelledby={`${id}-title`}>
      <div>
        <h2 id={`${id}-title`}>{title}</h2>
        {about && <p>{about}</p>}
      </div>
      <div>{children}</div>
    </section>
  );
}

/** A line in a section: a mark, what it is, a note, and what can be done. */
export function Entry({
  mark,
  children,
  note,
  action,
}: {
  mark: "done" | "next" | "bad";
  children: React.ReactNode;
  note?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="entry">
      <i className={`mark ${mark}`} />
      <span className="entry-main">{children}</span>
      {note && <span className="entry-note">{note}</span>}
      {action}
    </div>
  );
}
