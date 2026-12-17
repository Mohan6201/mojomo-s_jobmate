import './styles/tokens.css';
import './styles/tailwind.css';
import './styles/workspace.css';

export const metadata = {
  title: 'Jobmate Workspace',
  description: 'Review job matches and track your applications.',
};

export default function Layout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
