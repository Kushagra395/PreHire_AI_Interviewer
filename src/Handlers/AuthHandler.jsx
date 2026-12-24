import { db } from "@/config/firebaseConfig";
import { useFirebaseAuth } from "@/Provider/FirebaseAuthProvider";
import LoaderPage from "@/Pages/LoaderPage";
import { useAuth, useUser } from "@clerk/clerk-react";
import { doc, getDoc, serverTimestamp, setDoc } from "firebase/firestore";
import { useEffect, useRef, useState } from "react";

const AuthHandler = () => {
  const { isSignedIn } = useAuth();
  const { user } = useUser();
  const { bridgeEnabled, firebaseReady, firebaseUid } = useFirebaseAuth();
  const [loading, setLoading] = useState(false);
  const syncedUidRef = useRef(null);

  useEffect(() => {
    if (!isSignedIn || !user) {
      syncedUidRef.current = null;
      return;
    }

    // When the Clerk->Firebase bridge is enabled, wait until Firebase Auth confirms matching UID
    if (bridgeEnabled && (!firebaseReady || firebaseUid !== user.id)) {
      return;
    }

    if (syncedUidRef.current === user.id) return;
    syncedUidRef.current = user.id;

    const storeUserData = async () => {
      setLoading(true);
      try {
        const userSnap = await getDoc(doc(db, "users", user.id));
        if (!userSnap.exists()) {
          const userData = {
            id: user.id,
            phoneNo: user.primaryPhoneNumber?.phoneNumber || "N/A",
            name: user.fullName || user.firstName || "Anonymous",
            email: user.primaryEmailAddress?.emailAddress || "N/A",
            imageUrl: user.imageUrl,
            createdAt: serverTimestamp(),
            updateAt: serverTimestamp(),
          };
          await setDoc(doc(db, "users", user.id), userData);
        }
      } catch (error) {
        syncedUidRef.current = null;
        console.error("Error on storing the user data:", error);
      } finally {
        setLoading(false);
      }
    };

    storeUserData();
  }, [isSignedIn, user, bridgeEnabled, firebaseReady, firebaseUid]);

  if (loading) {
    return <LoaderPage />;
  }

  return null;
};

export default AuthHandler;
