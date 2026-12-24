import LayoutRoutes from './Layouts(routes)/LayoutRoutes';
import { FirebaseAuthProvider } from './Provider/FirebaseAuthProvider';

function App() {
  return (
    <FirebaseAuthProvider>
      <LayoutRoutes />
    </FirebaseAuthProvider>
  );
}

export default App;
