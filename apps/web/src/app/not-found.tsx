import Link from "next/link";

export const metadata = { title: "Page not found" };

/** An address the app has nothing at, or a record that is gone. */
export default function NotFound() {
  return (
    <>
      <header className="head">
        <div>
          <h1 className="title">There is nothing here</h1>
          <p className="say">The address may be mistyped, or what it pointed to is gone.</p>
        </div>
      </header>
      <div className="lost">
        <p aria-hidden="true">404</p>
        <Link className="btn ink" href="/today">
          Go to Today
        </Link>
      </div>
    </>
  );
}
