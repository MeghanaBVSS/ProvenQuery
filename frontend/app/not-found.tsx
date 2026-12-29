import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Empty } from "@/components/ui/primitives";

export default function NotFound() {
  return <Empty title="This page does not exist" action={<Button asChild><Link href="/">Go to the overview</Link></Button>} />;
}
