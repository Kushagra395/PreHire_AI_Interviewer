import React from 'react'
import { SignIn } from '@clerk/clerk-react';

const LoginPage = () => {
  return (
    <div>
      <SignIn
        fallbackRedirectUrl="/interviews"
        signUpUrl="/signup"
      />
    </div>
  )
}

export default LoginPage
