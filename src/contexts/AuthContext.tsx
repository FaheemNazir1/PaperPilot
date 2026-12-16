import React, { createContext, useContext, useEffect, useState } from 'react';
import {
  User,
  signInWithPopup,
  signInWithEmailAndPassword,
  createUserWithEmailAndPassword,
  sendPasswordResetEmail,
  updateProfile,
  signOut as firebaseSignOut,
  onAuthStateChanged,
  AuthError,
} from 'firebase/auth';
import { auth, googleProvider, isFirebaseConfigured } from '../lib/firebase';
import { api } from '../lib/api';
import { AuthUserProfile } from '../types';

export interface AuthContextType {
  currentUser: User | null;
  userProfile: AuthUserProfile | null;
  loading: boolean;
  signInWithGoogle: () => Promise<User>;
  signInWithIdentifier: (identifier: string, password: string) => Promise<User>;
  signUpWithEmail: (fullName: string, email: string, password: string, username?: string) => Promise<User>;
  sendPasswordReset: (email: string) => Promise<void>;
  signOut: () => Promise<void>;
  isConfigured: boolean;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

function requireFirebaseConfigured(): void {
  if (!isFirebaseConfigured()) {
    throw new Error(
      'Firebase configuration is missing or incomplete in .env.local. Please provide your VITE_FIREBASE_* credentials.',
    );
  }
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [userProfile, setUserProfile] = useState<AuthUserProfile | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  useEffect(() => {
    if (!isFirebaseConfigured()) {
      setLoading(false);
      return;
    }

    const unsubscribe = onAuthStateChanged(
      auth,
      (user) => {
        setCurrentUser(user);
        setLoading(false);
        if (user) {
          api.getAuthMe().then(setUserProfile).catch(() => setUserProfile(null));
        } else {
          setUserProfile(null);
        }
      },
      (error) => {
        console.error('Firebase Auth state error:', error);
        setLoading(false);
      },
    );

    return () => unsubscribe();
  }, []);

  const signInWithGoogle = async (): Promise<User> => {
    requireFirebaseConfigured();
    try {
      const result = await signInWithPopup(auth, googleProvider);
      setCurrentUser(result.user);
      api.getAuthMe().then(setUserProfile).catch(() => undefined);
      return result.user;
    } catch (error) {
      const authError = error as AuthError;
      console.error('Google Sign-In Error:', authError.code, authError.message);
      throw authError;
    }
  };

  const signInWithIdentifier = async (identifier: string, password: string): Promise<User> => {
    requireFirebaseConfigured();
    const clean = identifier.trim();
    if (!clean) {
      throw new Error('Please enter your email address or username.');
    }
    let email = clean;
    if (!clean.includes('@')) {
      const verified = await api.verifyUsernameSignIn(clean, password);
      email = verified.email;
    }
    const result = await signInWithEmailAndPassword(auth, email, password);
    setCurrentUser(result.user);
    api.getAuthMe().then(setUserProfile).catch(() => undefined);
    return result.user;
  };

  const signUpWithEmail = async (
    fullName: string,
    email: string,
    password: string,
    username?: string,
  ): Promise<User> => {
    requireFirebaseConfigured();
    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();
    const trimmedUsername = (username || '').trim();

    if (trimmedUsername) {
      const check = await api.checkUsernameAvailable(trimmedUsername);
      if (!check.valid) {
        throw new Error(check.message || 'Username format is invalid.');
      }
      if (!check.available) {
        throw new Error('This username is already taken. Please choose another.');
      }
    }

    const cred = await createUserWithEmailAndPassword(auth, trimmedEmail, password);
    if (trimmedName) {
      await updateProfile(cred.user, { displayName: trimmedName });
    }
    try {
      const prof = await api.registerUserProfile(trimmedName, trimmedUsername || undefined);
      setUserProfile(prof);
    } catch {
      // Profile sync is retried automatically on next /auth/me call
    }
    setCurrentUser(cred.user);
    return cred.user;
  };

  const sendPasswordReset = async (email: string): Promise<void> => {
    requireFirebaseConfigured();
    const cleanEmail = email.trim();
    if (!cleanEmail || !cleanEmail.includes('@')) {
      throw new Error('Please enter the email address associated with your account.');
    }
    await sendPasswordResetEmail(auth, cleanEmail);
  };

  const signOut = async (): Promise<void> => {
    try {
      await firebaseSignOut(auth);
      setCurrentUser(null);
      setUserProfile(null);
    } catch (error) {
      console.error('Sign Out Error:', error);
      throw error;
    }
  };

  const value: AuthContextType = {
    currentUser,
    userProfile,
    loading,
    signInWithGoogle,
    signInWithIdentifier,
    signUpWithEmail,
    sendPasswordReset,
    signOut,
    isConfigured: isFirebaseConfigured(),
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};
