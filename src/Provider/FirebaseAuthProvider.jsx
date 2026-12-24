import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/clerk-react";
import { onAuthStateChanged, signInWithCustomToken, signOut } from "firebase/auth";
import { auth } from "@/config/firebaseConfig";
import { prehireApi } from "@/lib/api";

const BRIDGE_ENABLED = import.meta.env.VITE_FIREBASE_AUTH_BRIDGE_ENABLED === "true";

const FirebaseAuthContext = createContext({
  bridgeEnabled: BRIDGE_ENABLED,
  firebaseReady: !BRIDGE_ENABLED,
  firebaseLoading: false,
  firebaseUid: null,
  firebaseError: null,
  retryFirebaseAuth: () => {},
});

export function FirebaseAuthProvider({ children }) {
  const { isLoaded, isSignedIn, userId, getToken } = useAuth();
  const [firebaseUid, setFirebaseUid] = useState(null);
  const [firebaseLoading, setFirebaseLoading] = useState(false);
  const [firebaseError, setFirebaseError] = useState(null);
  const [authListenerLoaded, setAuthListenerLoaded] = useState(!BRIDGE_ENABLED);
  const [retryNonce, setRetryNonce] = useState(0);
  const inFlightForUidRef = useRef(null);

  // Single authoritative Firebase Auth state observer
  useEffect(() => {
    if (!BRIDGE_ENABLED) return undefined;

    const unsubscribe = onAuthStateChanged(auth, (fbUser) => {
      setFirebaseUid(fbUser ? fbUser.uid : null);
      setAuthListenerLoaded(true);
    });
    return () => unsubscribe();
  }, []);

  // Exchange Clerk JWT for Firebase custom token when bridge is enabled
  useEffect(() => {
    if (!BRIDGE_ENABLED || !isLoaded || !authListenerLoaded) return;

    let cancelled = false;

    const syncFirebaseSession = async () => {
      if (!isSignedIn || !userId) {
        inFlightForUidRef.current = null;
        setFirebaseError(null);
        setFirebaseLoading(false);
        if (auth.currentUser) {
          await signOut(auth).catch(() => {});
        }
        return;
      }

      if (firebaseUid === userId) {
        inFlightForUidRef.current = null;
        setFirebaseError(null);
        setFirebaseLoading(false);
        return;
      }

      // Avoid duplicate concurrent token-exchange calls (e.g. React StrictMode)
      if (inFlightForUidRef.current === userId) return;
      inFlightForUidRef.current = userId;

      setFirebaseLoading(true);
      setFirebaseError(null);

      try {
        // Ensure a stale mismatched Firebase session is cleared first
        if (auth.currentUser && auth.currentUser.uid !== userId) {
          await signOut(auth).catch(() => {});
        }

        const clerkToken = await getToken();
        if (!clerkToken) {
          throw new Error("Could not retrieve Clerk session token. Please sign in again.");
        }

        const { firebase_token } = await prehireApi.getFirebaseCustomToken(clerkToken);
        if (cancelled) return;
        await signInWithCustomToken(auth, firebase_token);
        // `firebaseUid` is updated strictly by `onAuthStateChanged` above
      } catch (err) {
        if (!cancelled) {
          inFlightForUidRef.current = null;
          setFirebaseError(
            err?.message || "Failed to authenticate with Firebase."
          );
        }
      } finally {
        if (!cancelled) {
          setFirebaseLoading(false);
        }
      }
    };

    syncFirebaseSession();
    return () => {
      cancelled = true;
    };
  }, [isLoaded, isSignedIn, userId, authListenerLoaded, firebaseUid, getToken, retryNonce]);

  const retryFirebaseAuth = useCallback(() => {
    inFlightForUidRef.current = null;
    setFirebaseError(null);
    setRetryNonce((n) => n + 1);
  }, []);

  const firebaseReady = !BRIDGE_ENABLED
    ? Boolean(isLoaded)
    : Boolean(isLoaded && authListenerLoaded && isSignedIn && userId && firebaseUid === userId);

  return (
    <FirebaseAuthContext.Provider
      value={{
        bridgeEnabled: BRIDGE_ENABLED,
        firebaseReady,
        firebaseLoading,
        firebaseUid,
        firebaseError,
        retryFirebaseAuth,
      }}
    >
      {children}
    </FirebaseAuthContext.Provider>
  );
}

// eslint-disable-next-line react-refresh/only-export-components
export function useFirebaseAuth() {
  return useContext(FirebaseAuthContext);
}
