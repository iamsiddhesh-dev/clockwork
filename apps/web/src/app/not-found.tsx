import Link from "next/link";

export const metadata = { title: "Nothing here" };

export default function NotFound() {
  return (
    <div className="empty">
      <h2>There is nothing at this address</h2>
      <p>The link may be mistyped, or what it pointed to is gone.</p>
      <Link className="btn" href="/">
        Go to Clockwork
      </Link>
    </div>
  );
}
