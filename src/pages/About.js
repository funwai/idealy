import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import secLogo from '../data-sources/matrix/sec.png';
import beaLogo from '../data-sources/matrix/bea.png';
import companiesHouseLogo from '../data-sources/matrix/companies-house.png';
import onsLogo from '../data-sources/matrix/ons.png';
import wikipediaLogo from '../data-sources/matrix/wikipedia.png';
import guardianLogo from '../data-sources/matrix/guardian.png';

const DATA_SOURCE_LOGOS = [
  { src: secLogo, alt: 'U.S. Securities and Exchange Commission' },
  { src: beaLogo, alt: 'Bureau of Economic Analysis' },
  { src: companiesHouseLogo, alt: 'Companies House' },
  { src: onsLogo, alt: 'Office for National Statistics' },
  { src: wikipediaLogo, alt: 'Wikipedia' },
  { src: guardianLogo, alt: 'The Guardian' },
];

function About() {
  // Vanta.js background effect
  const vantaRef = useRef(null);

  // Initialize Vanta.js background
  useEffect(() => {
    const initVanta = () => {
      if (window.VANTA) {
        vantaRef.current = window.VANTA.NET({
          el: "#vanta-background-about",
          mouseControls: true,
          touchControls: true,
          gyroControls: false,
          minHeight: 200.00,
          minWidth: 200.00,
          scale: 1.00,
          scaleMobile: 1.00,
          color: 0x2b254b,
          backgroundColor: 0xf4ece9
        });
      }
    };

    // Try to initialize immediately
    initVanta();

    // If VANTA isn't available yet, wait for it
    if (!window.VANTA) {
      const checkVanta = setInterval(() => {
        if (window.VANTA) {
          initVanta();
          clearInterval(checkVanta);
        }
      }, 100);
    }

    // Cleanup function
    return () => {
      if (vantaRef.current) {
        vantaRef.current.destroy();
      }
    };
  }, []);

  return (
    <div className="companies-page">
      {/* Vanta.js Background Container */}
      <div id="vanta-background-about" className="vanta-background-about"></div>
      
      <div className="companies-container">
        <h1>A B O U T</h1>
        
        <section className="about-section">
          <h2>What is Kurio?</h2>
          <div className="definition-box">
            <p>
              <b>curio (Kurio, alternative spelling)</b> /ˈkjʊərɪəʊ/
              <br/>
              <b>noun</b>
              <br/>
              a rare, unusual, or intriguing object.
            </p>
          </div>
          <p>
            If you've ever wondered how a seemingly free service, such as browsing videos on the web, can ultimately be profitable for the video creator or thought about how the profit and losses of a company compare against that of a government, you've come to the right place. These individual 'kurios' (kernels of what could be more elaborate questions) are often shrugged off as mere inconveniences at an arbitrary point in time. For each of these kurios, we nourish these kernels with necessary numbers and analytics, such that they can lead to insights and general business awareness.
          </p>
        </section>

        <section className="about-section">
          <h2>Our Mission</h2>
          <p>
            Our mission is to provide data-driven, unbiased insights into global companies that you may interact with on a regular basis. There may be hundreds of millions of companies and institutions in the world, but they are by no means all unique - we aim to uncover patterns about these companies that naturally emerge.
          </p>
        </section>

        <section className="about-section">
          <h2>Our Data Sources</h2>
          <p>
            We endeavour to use only publicly available data where appropriate and cross-check our sources. Some example data sources are as below:
          </p>
          <div className="data-source-logos">
            {DATA_SOURCE_LOGOS.map((logo) => (
              <div key={logo.alt} className="data-source-logo-cell">
                <img
                  src={logo.src}
                  loading="lazy"
                  alt={logo.alt}
                  className="data-source-logo"
                />
              </div>
            ))}
          </div>
        </section>

        <section className="about-section">
          <h2>Check out our features</h2>
          <div className="features-grid">
            <div className="feature">
              <h3>Ask Kurio</h3>
              <p>
                Enter a ticker or company name, then ask a question.
                The answer comes from that company's 10-K.
                <Link to="/" className="clickable-text"> Ask a question</Link>
              </p>
            </div>
            <div className="feature">
              <h3>Check the filings</h3>
              <p>
                The Companies page lists which companies and years are available, and opens the financial statements.
                <Link to="/Companies/data-availability" className="clickable-text"> See the filings</Link>
              </p>
            </div>
            <div className="feature">
              <h3>Read the insights</h3>
              <p>
                The Insights page holds the articles on companies, indexes, and how money moves through a business.
                <Link to="/Insights" className="clickable-text"> Read the articles</Link>
              </p>
            </div>
          </div>
        </section>

        


      </div>
    </div>
  );
}

export default About;
