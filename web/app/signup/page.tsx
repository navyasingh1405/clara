import { AuthForm } from "@/components/AuthForm";

export const metadata = { title: "Create your workspace · Clara" };

export default function SignUpPage() {
  return <AuthForm mode="signup" />;
}
