const form = document.querySelector('#signin-form');
const button = form.querySelector('button');
const status = document.querySelector('#signin-status');
const password = form.elements.password;
const confirmation = form.elements.confirmation;
let setup;

async function loadAccount() {
  try {
    const response = await fetch('/api/session');
    if (!response.ok) throw new Error('Could not read the local account. Try reloading.');
    const account = await response.json();
    if (account.signedIn) return enterWorkspace();
    setup = !account.initialized;
    document.querySelector('#signin-heading').textContent = setup ? 'Create your local account' : 'Sign in to Jobmate';
    document.querySelector('#signin-description').textContent = setup
      ? 'Choose a password with at least 12 characters. This account is for this device.'
      : 'Enter your workspace password to continue.';
    button.textContent = setup ? 'Create account' : 'Sign in';
    button.disabled = false;
    document.querySelector('#signin-confirm').hidden = !setup;
    confirmation.disabled = !setup;
    confirmation.required = setup;
    password.autocomplete = setup ? 'new-password' : 'current-password';
  } catch (error) {
    status.textContent = error.message;
  }
}

function enterWorkspace() {
  const section = location.hash.replace(/^#/, '');
  const hash = /^[a-z-]+$/.test(section) ? '#' + section : '';
  location.replace('/' + hash);
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (button.disabled) return;
  if (setup && password.value !== confirmation.value) {
    status.textContent = 'The two passwords do not match.';
    return;
  }
  button.disabled = true;
  status.textContent = '';
  try {
    const response = await fetch('/api/session/' + (setup ? 'setup' : 'signin'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: password.value })
    });
    const result = await response.json();
    if (response.status === 409) await loadAccount();
    if (!response.ok) throw new Error(result.error || 'Could not sign in.');
    enterWorkspace();
  } catch (error) {
    status.textContent = error.message;
    password.value = '';
    confirmation.value = '';
    password.focus();
    button.disabled = false;
  }
});
loadAccount();
