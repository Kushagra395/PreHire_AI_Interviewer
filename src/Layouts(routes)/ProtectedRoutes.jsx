import React from 'react';
import { useAuth } from '@clerk/clerk-react';
import { useFirebaseAuth } from '@/Provider/FirebaseAuthProvider';
import LoaderPage from '@/Pages/LoaderPage';
import { Navigate } from 'react-router-dom';
import { Button } from '@/components/button';
import { AlertCircle, RotateCcw } from 'lucide-react';

const ProtectedRoutes = ({ children }) => {
  const { isSignedIn, isLoaded } = useAuth();
  const { bridgeEnabled, firebaseReady, firebaseError, retryFirebaseAuth } = useFirebaseAuth();

  if (!isLoaded) {
    return <LoaderPage />;
  }

  if (!isSignedIn) {
    return <Navigate to="/signin" replace />;
  }

  // When Clerk->Firebase bridge is enabled, hold protected Firestore pages until UID matches
  if (bridgeEnabled && !firebaseReady) {
    if (firebaseError) {
      return (
        <div className="min-h-[60vh] flex items-center justify-center p-6">
          <div className="max-w-md w-full rounded-lg border border-red-200 bg-red-50 p-6 space-y-4">
            <div className="flex items-start gap-3 text-red-800">
              <AlertCircle className="w-5 h-5 mt-0.5 shrink-0" />
              <div>
                <h2 className="font-semibold text-base">Database authentication failed</h2>
                <p className="text-sm mt-1">{firebaseError}</p>
              </div>
            </div>
            <Button
              type="button"
              onClick={retryFirebaseAuth}
              className="bg-violet-600 hover:bg-violet-700 text-white"
            >
              <RotateCcw className="w-4 h-4 mr-2" />
              Retry Connection
            </Button>
          </div>
        </div>
      );
    }
    return <LoaderPage message="Connecting securely..." />;
  }

  return children;
};

export default ProtectedRoutes;
