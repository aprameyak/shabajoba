import { SITE_URL } from '@/lib/site';
import { getAllListingsData } from '@/lib/listings';
import JobsClient from '@/components/JobsClient';

export default function Home() {
  const data = getAllListingsData();
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{
          __html: JSON.stringify({
            "@context": "https://schema.org",
            "@type": "WebSite",
            name: "Shabajoba",
            url: SITE_URL,
            description:
              "Find electrical engineering internships and co-ops in the United States and Canada.",
          }),
        }}
      />
      <JobsClient data={data} />
    </>
  );
}
