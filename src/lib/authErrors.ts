/**
 * Maps Firebase Authentication error codes and API errors to clear, helpful UI messages.
 */
export function friendlyAuthError(err: unknown, fallback = 'Authentication failed. Please try again.'): string {
  const authErr = err as { code?: string; message?: string };
  const code = authErr?.code || '';

  switch (code) {
    case 'auth/invalid-credential':
    case 'auth/wrong-password':
    case 'auth/user-not-found':
      return 'Incorrect email/username or password. Please check your credentials and try again.';
    case 'auth/invalid-email':
      return 'Please enter a valid email address.';
    case 'auth/email-already-in-use':
      return 'An account with this email already exists. Try signing in or resetting your password.';
    case 'auth/weak-password':
      return 'Password is too weak. Use at least 6 characters with letters and numbers.';
    case 'auth/too-many-requests':
      return 'Too many attempts detected. Please wait a few minutes before trying again.';
    case 'auth/user-disabled':
      return 'This account has been disabled. Contact support if this is unexpected.';
    case 'auth/popup-closed-by-user':
      return 'The Google sign-in window was closed before completing.';
    case 'auth/cancelled-popup-request':
      return 'Sign-in was cancelled due to another active popup request.';
    case 'auth/popup-blocked':
      return 'Google sign-in popup was blocked by your browser. Please allow popups for this site.';
    case 'auth/network-request-failed':
      return 'Network error connecting to Firebase Authentication. Check your internet connection.';
    case 'auth/invalid-api-key':
    case 'auth/api-key-not-valid':
      return 'Invalid Firebase API Key. Please verify VITE_FIREBASE_API_KEY in .env.local.';
    case 'auth/unauthorized-domain':
      return 'This domain is not authorized in Firebase Console > Authentication > Settings > Authorized domains.';
    default:
      return authErr?.message || fallback;
  }
}
