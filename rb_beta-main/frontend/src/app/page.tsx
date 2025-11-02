'use client';

import Hero from '@/components/Hero';
import Footer from '@/components/Footer';
import FeaturesGrid from '@/components/FeaturesGrid';
import AnimatedBackground from '@/components/AnimatedBackground';
import AnimatedLottie from '@/components/AnimatedLottie';
import FloatingBlobs from '@/components/FloatingBlobs';
import BuiltForEveryone from '@/components/BuiltForEveryone';

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL ??
  process.env.NEXT_PUBLIC_API_BASE ??
  "http://127.0.0.1:5000";


export default function Home() {
  return (
    <div className="relative overflow-hidden">
      {/* Background layers */}
      <AnimatedBackground />
      <FloatingBlobs />

      {/* Page Content */}
      <main className="relative z-10 space-y-20 px-4 sm:px-8 md:px-16">
        <Hero />
        <FeaturesGrid />
        <BuiltForEveryone />
        <AnimatedLottie />
      </main>

      {/* Footer */}
      <Footer />
    </div>
  );
}
