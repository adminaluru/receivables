// Content of the Kalven Technologies public site, migrated from the original kalventech.com pages.
// Each page is trusted, static HTML rendered inside SitePage; edit the text here directly.
// Images and PDFs live in public/site/. The product's name comes from APP_NAME (src/brand.ts).
import { APP_NAME } from '../brand'

export interface SitePageContent {
  /** Route in this app. */
  path: string
  /** File name on the old site, so old links (comp-profile.html, ...) keep working. */
  legacy: string
  title: string
  /** Breadcrumb parent, e.g. 'Company'. */
  section: string
  banner: string
  html: string
}

export const SITE_PAGES: SitePageContent[] = [
  {
    path: '/customers',
    legacy: 'clients-roster.html',
    title: `Roster`,
    section: `Clients`,
    banner: '/site/images/banner_roster.jpg',
    html: `<div class="k-logo-grid">
<div class="k-logo-card">
<a href="http://www.allstate.com/" rel="noopener noreferrer" target="_blank"><img alt="Allstate Insurance" loading="lazy" src="/site/images/roster/allstate.gif"/></a>
<p class="k-logo-title"><a href="http://www.allstate.com/" rel="noopener noreferrer" target="_blank">Allstate Insurance</a></p>
</div>
<div class="k-logo-card">
<a href="https://home.americanexpress.com/home/mt_personal.shtml" rel="noopener noreferrer" target="_blank"><img alt="American Express" loading="lazy" src="/site/images/roster/am-ex.gif"/></a>
<p class="k-logo-title"><a href="https://home.americanexpress.com/home/mt_personal.shtml" rel="noopener noreferrer" target="_blank">American Express</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.thedoctorcompany.com/" rel="noopener noreferrer" target="_blank"><img alt="The Doctors Company" loading="lazy" src="/site/images/roster/tdc.gif"/></a>
<p class="k-logo-title"><a href="http://www.thedoctorcompany.com/" rel="noopener noreferrer" target="_blank">The Doctors Company</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.pronouncedtechnologies.com/" rel="noopener noreferrer" target="_blank"><img alt="Pronounced Technologies" loading="lazy" src="/site/images/roster/prounouced.gif"/></a>
<p class="k-logo-title"><a href="http://www.pronouncedtechnologies.com/" rel="noopener noreferrer" target="_blank">Pronounced Technologies</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.ncr.com/" rel="noopener noreferrer" target="_blank"><img alt="NCR Data Corp" loading="lazy" src="/site/images/roster/ncr.gif"/></a>
<p class="k-logo-title"><a href="http://www.ncr.com/" rel="noopener noreferrer" target="_blank">NCR Data Corp</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.genesisit.co.uk/" rel="noopener noreferrer" target="_blank"><img alt="Genesis Business Systems" loading="lazy" src="/site/images/roster/genesis.gif"/></a>
<p class="k-logo-title"><a href="http://www.genesisit.co.uk/" rel="noopener noreferrer" target="_blank">Genesis Business Systems</a></p>
</div>
<div class="k-logo-card">
<a href="http://firstsavingsbank.com/" rel="noopener noreferrer" target="_blank"><img alt="First Savings Bank" loading="lazy" src="/site/images/roster/first-saving.gif"/></a>
<p class="k-logo-title"><a href="http://firstsavingsbank.com/" rel="noopener noreferrer" target="_blank">First Savings Bank</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.first-online.com/" rel="noopener noreferrer" target="_blank"><img alt="First Card Services" loading="lazy" src="/site/images/roster/firstcard.gif"/></a>
<p class="k-logo-title"><a href="https://www.first-online.com/Default.aspx" rel="noopener noreferrer" target="_blank">First Card Services</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.trilogyenvironmental.com/" rel="noopener noreferrer" target="_blank"><img alt="Trilogy" loading="lazy" src="/site/images/roster/trilogy.gif"/></a>
<p class="k-logo-title"><a href="http://www.trilogyenvironmental.com/" rel="noopener noreferrer" target="_blank">Trilogy Group International</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.citibank.com/us/index.htm" rel="noopener noreferrer" target="_blank"><img alt="Citibank" loading="lazy" src="/site/images/roster/citi.gif"/></a>
<p class="k-logo-title"><a href="http://www.citibank.com/us/home.htm" rel="noopener noreferrer" target="_blank">Citibank</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.hennepincounty.com/" rel="noopener noreferrer" target="_blank"><img alt="Hennepin County" loading="lazy" src="/site/images/roster/heeny.gif"/></a>
<p class="k-logo-title"><a href="http://www.hennepincounty.com/" rel="noopener noreferrer" target="_blank">Hennepin County</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.bankone.com/" rel="noopener noreferrer" target="_blank"><img alt="Bank One" loading="lazy" src="/site/images/roster/bankone.gif"/></a>
<p class="k-logo-title"><a href="https://www.chase.com/" rel="noopener noreferrer" target="_blank">Bank One</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.iig.com/" rel="noopener noreferrer" target="_blank"><img alt="Interstate Insurance Group" loading="lazy" src="/site/images/roster/iig.gif"/></a>
<p class="k-logo-title"><a href="http://www.iig.com/" rel="noopener noreferrer" target="_blank">Interstate Insurance Group</a></p>
</div>
<div class="k-logo-card">
<a href="http://clickserve.cc-dt.com/link/click?lid=41000000000297690" rel="noopener noreferrer" target="_blank"><img alt="Verizon" loading="lazy" src="/site/images/roster/ver.gif"/></a>
<p class="k-logo-title"><a href="http://clickserve.cc-dt.com/link/click?lid=41000000000297690" rel="noopener noreferrer" target="_blank">Verizon</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.cmegroup.com/" rel="noopener noreferrer" target="_blank"><img alt="Chicago Mercantile Exchange" loading="lazy" src="/site/images/roster/cme.gif"/></a>
<p class="k-logo-title"><a href="http://www.cmegroup.com/" rel="noopener noreferrer" target="_blank">Chicago Mercantile Exchange</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.sears.com/" rel="noopener noreferrer" target="_blank"><img alt="Sears" loading="lazy" src="/site/images/roster/sears.gif"/></a>
<p class="k-logo-title"><a href="http://www.sears.com/" rel="noopener noreferrer" target="_blank">Sears</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.convergys.com/" rel="noopener noreferrer" target="_blank"><img alt="Convergys" loading="lazy" src="/site/images/roster/conve.gif"/></a>
<p class="k-logo-title"><a href="http://www.convergys.com/" rel="noopener noreferrer" target="_blank">Convergys</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.duke-energy.com/residential.asp" rel="noopener noreferrer" target="_blank"><img alt="Duke Energy" loading="lazy" src="/site/images/roster/duke.gif"/></a>
<p class="k-logo-title"><a href="http://www.duke-energy.com/residential.asp" rel="noopener noreferrer" target="_blank">Duke Energy</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.motorola.com/consumers/v/index.jsp?vgnextoid=563a4ecf308df110VgnVCM1000008406b00aRCRD&amp;vgnextnoice=1" rel="noopener noreferrer" target="_blank"><img alt="Motorola" loading="lazy" src="/site/images/roster/motorola.gif"/></a>
<p class="k-logo-title"><a href="http://www.motorola.com/consumers/v/index.jsp?vgnextoid=563a4ecf308df110VgnVCM1000008406b00aRCRD&amp;vgnextnoice=1" rel="noopener noreferrer" target="_blank">Motorola</a></p>
</div>
<div class="k-logo-card">
<a href="http://www.aon.com/default.jsp" rel="noopener noreferrer" target="_blank"><img alt="AON" loading="lazy" src="/site/images/roster/aon.gif"/></a>
<p class="k-logo-title"><a href="http://www.aon.com/default.jsp" rel="noopener noreferrer" target="_blank">AON Insurance</a></p>
</div>
<div class="k-logo-card">
<a href="https://www.kellyengineering.com/" rel="noopener noreferrer" target="_blank"><img alt="Kelly Engineering Services" loading="lazy" src="/site/images/roster/kelly-engineering.png"/></a>
<p class="k-logo-title"><a href="https://www.kellyengineering.com/" rel="noopener noreferrer" target="_blank">Kelly Engineering Services</a></p>
</div>
<div class="k-logo-card">
<a href="https://flowone.in/" rel="noopener noreferrer" target="_blank"><img alt="Flowone" loading="lazy" src="/site/images/roster/flowone.svg"/></a>
<p class="k-logo-title"><a href="https://flowone.in/" rel="noopener noreferrer" target="_blank">Flowone</a></p>
</div>
</div>`,
  },
  {
    path: '/customers/testimonials',
    legacy: 'clients-testimonials.html',
    title: `Testimonials`,
    section: `Clients`,
    banner: '/site/images/banner_testimonials.jpg',
    html: `<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><a href="http://www.motorola.com/consumers/v/index.jsp?vgnextoid=563a4ecf308df110VgnVCM1000008406b00aRCRD&amp;vgnextnoice=1" rel="noopener noreferrer" target="_blank"><img alt="Motorola" loading="lazy" src="/site/images/testi-icon_1.jpg"/></a></p>
</div>
<div class="k-testimonial-body">
<h3>Alexander Lach</h3>
<h4>Motorola</h4>
<p>"I have been extremely pleased. These projects result in millions of dollars of annual savings. Your consultant has made significant contributions to these projects. His level of integrity is beyond reproach and he has always put in the highest level of effort requested."</p>
</div>
</div>
<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><a href="http://www.cmegroup.com/" rel="noopener noreferrer" target="_blank"><img alt="Chicago Mercantile Exchange" loading="lazy" src="/site/images/testi-icon_2.jpg"/></a></p>
</div>
<div class="k-testimonial-body">
<h3>Paul Peterson</h3>
<h4>Chicago Mercantile Exchange</h4>
<p>"Your consultant is a highly motivated and dedicated worker. He developed a price reporting/price display/web application that allows entry of bids and offers, sorts and displays them in real time to the trader pit and to the CME website. We thoroughly enjoyed his time with us at CME, and I believe he would be an asset at any organization"</p>
</div>
</div>
<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><a href="http://www.iig.com/" rel="noopener noreferrer" target="_blank"><img alt="Interstate Insurance Group" loading="lazy" src="/site/images/testi-icon_3.jpg"/></a></p>
</div>
<div class="k-testimonial-body">
<h3>Mary Henderson</h3>
<h4>Interstate Insurance Group</h4>
<p>"Your consultant continually exhibited a high level of commitment, competency and excellence. He has been involved in the design, development and testing phases of various projects in addition to research and documentation to define project architecture. He has aided junior members of the team with problems or questions and has the strength of being flexible in difficult situations." </p>
</div>
</div>
<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><img alt="ECMWOOD" loading="lazy" src="/site/images/testi-icon_4.jpg"/></p>
</div>
<div class="k-testimonial-body">
<h3>Shail Patel</h3>
<p>Cannot imagine how we used any other product. This system, MyEStore, not only cut our data entry time 75%, any data -entry errors we know before the order is sent, so we can go back and fix them and no longer get any charge backs for any late or missing orders."</p>
</div>
</div>
<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><a href="http://www.allstate.com/" rel="noopener noreferrer" target="_blank"><img alt="Allstate" loading="lazy" src="/site/images/testi-icon_5.jpg"/></a></p>
</div>
<div class="k-testimonial-body">
<h3>Dawn Heine</h3>
<h4>Allstate Insurance</h4>
<p>"I have been impressed with your consultant’s ability to work on any project or in any situation with little or no direction. He is open to new ideas and suggestions and catches on to processes very quickly. He is the one employee on my team that if given an opportunity, I would consider it an honor to work with him in the future."</p>
</div>
</div>
<div class="k-testimonial">
<div class="k-testimonial-logo">
<p><a href="http://www.trilogyenvironmental.com/" rel="noopener noreferrer" target="_blank"><img alt="Trilogy" loading="lazy" src="/site/images/testi-icon_6.jpg"/></a></p>
</div>
<div class="k-testimonial-body">
<h3>Ben Samson</h3>
<h4>Trilogy Group International</h4>
<p>"We wouldn’t have succeeded in our Sales and Marketing efforts without the reports your team has delivered on time and within the budget. Our folks are more productive and seems to be more enthusiastic about Kalven's tools."</p>
</div>
</div>`,
  },
  {
    path: '/partners',
    legacy: 'partners.html',
    title: `Partners`,
    section: ``,
    banner: '/site/images/banner_partners.jpg',
    html: `<div class="k-logo-grid">
<div class="k-logo-card">
<img alt="Oracle" loading="lazy" src="/site/images/partners/Oracle-Gold-Partner4.jpg"/>
</div>
<div class="k-logo-card">
<img alt="First Card Services" loading="lazy" src="/site/images/partners/firstcardservices.jpg"/>
</div>
<div class="k-logo-card">
<img alt="NextGen" loading="lazy" src="/site/images/partners/nextgen.jpg"/>
</div>
<div class="k-logo-card">
<img alt="Pronounced" loading="lazy" src="/site/images/partners/pronounced.jpg"/>
</div>
<div class="k-logo-card">
<img alt="Trilogy" loading="lazy" src="/site/images/partners/trilogy.jpg"/>
</div>
<div class="k-logo-card">
<img alt="TowerStrides" loading="lazy" src="/site/images/partners/towerstrides.jpg"/>
</div>
<div class="k-logo-card">
<img alt="Systems Integration Spl" loading="lazy" src="/site/images/partners/systemsintegrationspl.jpg"/>
</div>
<div class="k-logo-card">
<img alt="java.net" loading="lazy" src="/site/images/partners/java_net.jpg"/>
</div>
<div class="k-logo-card">
<img alt="KransInc" loading="lazy" src="/site/images/partners/kransInc.jpg"/>
</div>
</div>`,
  },
  {
    path: '/products/technology',
    legacy: 'product-tech.html',
    title: `Technology`,
    section: `Products`,
    banner: '/site/images/banner_product__technology.jpg',
    html: `<h2>Artificial Intelligence (AI) Solutions</h2>
<p>Kalven Technologies builds practical AI solutions that turn business data into decisions. We combine Machine Learning, Natural Language Processing and Computer Vision with our heritage in Supply Chain, Operations and Business Process Management to deliver measurable outcomes.</p>
<ul>
<li>Machine Learning models for demand forecasting, inventory optimization, predictive maintenance and quality analytics.</li>
<li>Document intelligence: AI that reads invoices, receipts, purchase orders and forms, and validates the data before it reaches your systems.</li>
<li>Generative AI assistants and knowledge search over enterprise documents, with role-based access and audit trails.</li>
<li>MLOps: model deployment, monitoring and retraining pipelines on AWS, Azure and Google Cloud.</li>
</ul>
<h2>Agentic AI</h2>
<p>Agentic AI goes beyond answering questions: AI agents plan multi-step work, use your business tools and systems, and complete tasks with people in the loop for review and approval.</p>
<ul>
<li>AI agents that automate end-to-end workflows such as expense and receivables processing, order entry, and supplier and carrier follow-up.</li>
<li>Multi-agent orchestration with human-in-the-loop checkpoints, so every important decision can be reviewed before it is applied.</li>
<li>Secure integration of agents with ERP, CRM and BPM platforms through APIs and standard tool protocols.</li>
<li>Governance built in: guardrails, evaluation, cost controls and full activity logs for every agent action.</li>
</ul>
<h2>ASN.1 based Tools/Frameworks</h2>
<p>Kalven Technologies provides tools and frameworks that make it simple to work with systems built using ASN.1 based messaging and data/field packing.</p>
<p><img alt="ACnT" loading="lazy" src="/site/images/acnt.gif"/></p>
<p>ASN.1 syntax Compiler/Translator, translates TIA/GSM ASN.1 messages to either XML, CSV formats. Reports can be generated based on the TAG MAPS and APPLICATION IDs.</p>
<p><img alt="ASN.1" loading="lazy" src="/site/images/tech_banner.jpg"/></p>
<a href="/site/scripts/images/image-0.jpg" rel="noopener" target="_blank"> Enlarge</a>
<p><img alt="ASN.1" loading="lazy" src="/site/images/tech_banner2.jpg"/></p>
<a href="/site/scripts/images/image-1.jpg" rel="noopener" target="_blank"> Enlarge</a>
<p><img alt="BioViewer" loading="lazy" src="/site/images/bioviewer.gif"/></p>
<p>ASN.1 based biometric data viewer that supports the OASIS XML Common Biometric Format (XCBF) encoded messages; These XML encodings are based on the ASN.1 schema defined in ANSI X9.84:2003 Biometrics Information Management and Security.</p>
<p><img alt="BioViewer" loading="lazy" src="/site/images/bioviewer_banner.jpg"/></p>
<a href="/site/scripts/images/image-2.jpg" rel="noopener" target="_blank"> Enlarge</a>
<h2>Healthcare Portals/Frameworks</h2>
<p><span class="k-bold">Physician OE Portal</span></p>
<p>An "end to end" Order Entry workflow portal built on "Pay as you use" or "Pay for Performance" model. This OE portal facilitates and increases physician office staff productivity. The configurable verification tools provide instant reporting capabilities on the order entry and receipt publish activities.</p><br/>
<p><img alt="Physician OE Portal" loading="lazy" src="/site/images/phy_banner.jpg"/></p>
<a href="/site/scripts/images/image-3.jpg" rel="noopener" target="_blank"> Enlarge</a>
<p><img alt="Physician OE Portal" loading="lazy" src="/site/images/phy_banner2.jpg"/></p>
<a href="/site/scripts/images/image-4.jpg" rel="noopener" target="_blank"> Enlarge</a>
<p><img alt="HLuView" loading="lazy" src="/site/images/hl.jpg"/></p>
<p>A comprehensive set of JAVA frameworks/packages for generating user friendly HL7 data presentation views.</p>`,
  },
  {
    path: '/products/supply-chain',
    legacy: 'product-sc.html',
    title: `Supply Chain`,
    section: `Products`,
    banner: '/site/images/banner_product_supply_chain.jpg',
    html: `<ul>
<li>Due the dynamics of the Supply chain, there has been a significant importance given to the way a Supplier or a carrier is chosen.</li>
<li>Furthermore, there has been an increasing necessity to provide a manufacturer with the right supply at the right time at the optimized cost with no compromises on quality. Suppliers are more and more looked as long term strategic partners as opposed to short term tactical suppliers. The manufacturers have moved from a purchasing mentality to a relations mentality.</li>
<li>To accomodate vision of building long term strategic partnership approach, a customizable Supply and Vendor Management Framework (system) is designed to choose the right strategic suppliers and carriers for your supply chain.</li>
</ul>
<p><img alt="SCPM System" loading="lazy" src="/site/images/sc_banner.gif"/></p>
<a href="/site/scripts/images/supply-chain.gif" rel="noopener" target="_blank"> Enlarge</a>`,
  },
  {
    path: '/products/operations',
    legacy: 'product-oper.html',
    title: `Operations`,
    section: `Products`,
    banner: '/site/images/banner_product_operations.jpg',
    html: `<ul>
<li>Manager's Box is a group of proprietary frameworks that are integrated into a performance management system to manage a group and the related performance metrics.</li>
<li>Theses frameworks are highly customizable to cater to various different industries in the market place.</li>
<li>Agile Methodology and Operation Management Concepts are employed to provide the efficiency.</li>
</ul>
<p><img alt="Manager Box A Group Performance Management System" loading="lazy" src="/site/images/operation_banner.gif"/></p>
<a href="/site/scripts/images/operations.gif" rel="noopener" target="_blank"> Enlarge</a>`,
  },
  {
    path: '/services/technology',
    legacy: 'services-indsol-tech.html',
    title: `Technology`,
    section: `Services`,
    banner: '/site/images/banner_services_technology.jpg',
    html: `<h4>AI and Agentic AI</h4>
<ul>
<li>AI strategy and readiness assessments: identify the business processes where AI delivers the highest return, and build a practical roadmap from pilot to production.</li>
<li>Machine Learning and Generative AI solutions: predictive analytics, demand forecasting, document intelligence and AI assistants over enterprise data.</li>
<li>Agentic AI: design, development and governance of AI agents that automate multi-step business workflows, with people in the loop for review and approval.</li>
<li>AI integration with existing ERP, CRM, BPM and cloud platforms (AWS, Azure, Google Cloud), with security, privacy and audit trails built in.</li>
<li>MLOps and AI operations: deployment, monitoring, evaluation and continuous improvement of models and agents in production.</li>
</ul>
<h4>Proficiency</h4>
<ul>
<li>Application of state of the art process and system development methodologies (Agile, CMM, CBD, RUP, Catalysis, 4Front, etc.,) to provide our clients with flexible, extensible, and reusable component based solutions maximizing their return on technology investment.</li>
<li>High-end Engineering solutions in VoIP, ACSE/ROSE, OSI, ASN.1/GSM/GPRS/Wireless Telecommunications domain.</li>
<li>Design, Develop and Deploy Web portals for clients in various domains.</li>
<li>Telecom Mediation (active, and near Real-time) expertise including RFI/RFP generation, Systems Analysis, Capacity Planning and Sizing needs, Mediation Product(s) Deployment and Production Support.</li>
<li>Expertise in Convergys RPM/CMM, Intec Mediation and Active Mediation Gateways.</li>
<li>Custom Adapter/Interceptor/SOA Connector design, development and deployment (both C++ and JAVA).</li>
<li>ASN.1 based solutions design, re-engineering and delivery with highest quality.</li>
<li>Enterprise Application Integration services in Healthcare domain, including SOA/Web services in HIPPA/HL7 arena.</li>
<li>Provide SAP and Oracle ERP systems integration/implementation services through various relationships.</li>
<li>Application porting services, expertise in porting C/C++ applications to JAVA and various flavors of UNIX.</li>
</ul>
<h4>Business Value</h4>
<p>Kalven understands our partners and clients needs to reliably deliver custom engineered solutions to meet mission critical business objectives. Our technology solutions are based on 6 guiding principles,</p>
<ul>
<li>Flexibility</li>
<li>Scalability</li>
<li>Customization</li>
<li>Integration </li>
<li>Sound Architecture </li>
<li>Performance </li>
</ul>
<p>Kalven’s dedicated Business Analysts gather and understand the stakeholder’s requirements and make sure that all the requirements are met from a Design, Development, Testing/QA, and Post-Production Point of view. We ensure that our technology solutions drive and deliver Business Value, Profitability and Customer Satisfaction at every stage of the Software Development Life Cycle.</p>`,
  },
  {
    path: '/services/supply-chain',
    legacy: 'services-indsol-sc.html',
    title: `Supply Chain`,
    section: `Services`,
    banner: '/site/images/banner_services_supply_chain.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Supply Chain Solutions turn your Supply Chain into Competency through our Optimized Contour Competency Model(OCC Model)</li>
<li>Supply Chain Model enhances your supply chain by optimizing the True Performance Indicators of your supply chain such as Inventory, Transportation, Cycle Time, Order &amp; Billing and Compliance.</li>
<li>From a cost perspective Inventory and Transportation have always played a big role in Supply Chain.</li>
<li>A Strategic Sourcing Solution Model realizes the importance of Strategic Sourcing and its costs.</li>
<li>The Solutions also cater to a more effective and efficient Order and Billing processes with a strong focus to International Trade Compliance.</li>
<li>Kalven’s Strategic Supply Chain Design include Supply chain Optimization, Facility Design, Site Selection, Strategic Supplier Partnership Programs.</li>
</ul>
<h4>Business Value</h4>
<ul>
<li>Supplier Relationship</li>
<li>Network Optimization</li>
<li>Reduced Inventory</li>
<li>Lean Six Sigma Process Flow</li>
<li>Cycle Time Modeling</li>
<li>Performance Management Models</li>
<li>Customer Satisfaction</li>
</ul>
<p>Kalven understands the importance of supply chain in the modern manufacturing world and the significance of forming strategic long term partnership with the suppliers and carriers to ensure a continuous flow of materials and goods across the supply chain. </p>`,
  },
  {
    path: '/services/bpm',
    legacy: 'services-indsol-bpm.html',
    title: `BPM`,
    section: `Services`,
    banner: '/site/images/banner_services_bpm.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Certified business and technical professionals address challenges in the BPM space with a comprehensive offering that ensures a smooth and swift implementation of industry BPM platforms including Pega Systems frameworks, Websphere/Lombardi, Weblogic/Oracle, and Microsoft BizTalk.</li>
<li>Kalven’s System Integration specialists extend their knowledge and experience to help customers implement BPM Solutions.</li>
<li>To guarantee the highest quality of implementation highly experienced architects are available to our resources and the client teams for knowledge transfer, on-the-job support and other types of engagement in implementation and to achieve client’s strategic business objectives.</li>
</ul>
<h4>Business Value</h4>
<ul>
<li>Kalven’s BPM Solutions are Structured on a Cost to Profit Transformation Model (CPT)</li>
<li>Kalven’s Solutions not only use the state of the Art Development Methodologies, but they also use a set of Operational (Synergy) and Performance (Lean Six Sigma Quality) Metrics to transform your Cost Center Business Unit to a Profit Center Business Unit.</li>
<li>The operational metrics to drive Customer Satisfaction and to create Synergies in our Processes are as follows:</li>
<li>Cost Savings</li>
<li>Added Value</li>
<li>Flexibility</li>
<li>Integration</li>
<li>Performance</li>
<li>Automation</li>
</ul>
<p>BPM also helps to manage end-to-end customer-facing processes, data consolidation, increased visibility, flexibility and integration and provides a common platform for the collaboration of Business and Technology. The four main BPM components include Process Engine, Business Analytics, Content Management and Collaboration Tools.</p>`,
  },
  {
    path: '/services/operations/business',
    legacy: 'services-indsol-oper-business.html',
    title: `Business`,
    section: `Services`,
    banner: '/site/images/banner_business.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Production Support Services, 24x7 support for UNIX and Windows based applications.</li>
<li>Kalven’s well trained and mentored resources have expertise in handling Severity 1 to Severity 4 issues in high availability and mission critical application and web environments.</li>
<li>Expertise in application builds, installs, patch, and release management areas.</li>
<li>Expert advice on getting maximum mileage out of relevant technologies.</li>
<li>Kalven’s teams are experienced in offshore and near-shore models. </li>
</ul>
<h4>Business Value</h4>
<ul>
<li>High Quality Service</li>
<li>Performance</li>
<li>Industry Expertise</li>
</ul>
<p>Kalven focuses on process development and proven technologies, this focus creates an environment that not only attracts the best talent in the industry, but also allows our expertise and processes to be refined and optimized for these types of solutions. These refinements contribute to the exceptional quality, reliable delivery, and cost leadership that Kalven has come be known for its T3 motto of Talent, Teamwork and Technology.</p>`,
  },
  {
    path: '/services/operations/industrial',
    legacy: 'services-indsol-oper-industrial.html',
    title: `Industrial`,
    section: `Services`,
    banner: '/site/images/banner_industrial.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Industry Operations Management Solutions are unique. The methodology we follow is called FORB(Funnel to Orbit) Methodology. This Methodology uses :</li>
<li>The state of the art Operations Research Concepts</li>
<li>Mathematical and Probability Distribution Models to drive efficiencies for your Business Processes with Value Added Activities and responsiveness to the Market Dynamics.</li>
<li>Provide expertise in Inventory, HR, Project, Customer and Performance Management areas.</li>
</ul>
<p><img alt="Operations Solutions(OS)" loading="lazy" src="/site/images/industrial_banner.gif"/></p>
<a href="/site/scripts/images/industrial.gif" rel="noopener" target="_blank"> Enlarge</a>
<p>Our Solutions include a comprehensive Planning Model for Demand and Production Processes in your business. It is critical for companies with seasonal demand patterns to plan ahead to adapt to the changing Business and Customers Needs.</p>`,
  },
  {
    path: '/services/operations/quality',
    legacy: 'services-indsol-oper-quality.html',
    title: `Quality`,
    section: `Services`,
    banner: '/site/images/banner_quality.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Our Quality Management Solutions incorporate state of the art Methodologies such as Lean Management, TQM, Six Sigma, and 5S to reduce waste, drive process efficiencies and solve complex Business Challenges.</li>
<li>Our Solutions are driven by</li>
<li>Precise understanding of the Customers Business and Needs.</li>
<li>Flexibility to changing Customers Requirements</li>
<li>Fact and Data Based Decision Making</li>
<li>Structured Approach too managing, improving and reinventing Business Processes to enhance Profitability and Quality</li>
</ul>
<p><img alt="Quality Management Solutions" loading="lazy" src="/site/images/quality_banner.gif"/></p>
<a href="/site/scripts/images/quality.gif" rel="noopener" target="_blank"> Enlarge</a>`,
  },
  {
    path: '/services/software-development',
    legacy: 'services-software.html',
    title: `Software Development`,
    section: `Services`,
    banner: '/site/images/banner_software_development.jpg',
    html: `<p>Kalven Technologies, Inc is a provider of object-oriented n-tier Component based, Adaptive Distributed Computing (ADC) solutions in the commercial market place.<br/><br/>
The software development and integration process is driven by a company's need to bring together disparate systems, critical information, and business processes to ensure that a company maximizes business value from its IT investments. A quality driven practice of engineering is a staple in Kalven Technologies approach to application design and development.<br/><br/>
Developing applications using scalable, component based and extensible architectures, Kalven makes certain that its client's current processes and systems are mapped against prioritized needs and future capabilities. The development of a new business solution must also leverage existing systems, data and processes appropriately.<br/><br/>
Following Component based application development expertise is offered at Kalven:</p>
<ul>
<li>Custom Application Development</li>
<li>COTS Integration</li>
<li>Performance Based Systems</li>
<li>Web-based, Client/Server, and Distributed Application Design and Development</li>
</ul>`,
  },
  {
    path: '/services/resource-augmentation',
    legacy: 'services-resource.html',
    title: `Resource Augmentation`,
    section: `Services`,
    banner: '/site/images/banner_resource_augmentation.jpg',
    html: `<h4>Proficiency</h4>
<ul>
<li>Engineering Staffing Solutions, Kalven was established on their ability to provide engineering expertise to solve clients' temporary and long term software engineering and development needs.</li>
<li>The engineering staff augmentation segment of Kalven is often the initial point of contact for project-based work in the future</li>
<li>Information Technology Resources, Every information systems need represents a unique case. Kalven's consultants work together with clients to provide advice and implement effective solutions. </li>
</ul>
<h4>Business Value</h4>
<ul>
<li>Strategic Thinking</li>
<li>Learning Cycle</li>
<li>Customer Satisfaction</li>
<li>Inherent Problem Solving</li>
</ul>
<p>Kalven and its associates understand the complexities of a company's internal and external environments, and our employees possess a sense of initiative, technical excellence, professional awareness and respect for any client's procedures/needs.</p>`,
  },
  {
    path: '/company/profile',
    legacy: 'comp-profile.html',
    title: `Profile`,
    section: `Company`,
    banner: '/site/images/banner_company_profile.jpg',
    html: `<p>Kalven Technologies, Inc is a leading provider of object-oriented n-tier Component based, Adaptive Distributed Computing (ADC) solutions, Supply Chain, Operations and Business Process Management Solutions to various industries.<br/><br/>
Kalven was started with an objective of assisting clients in achieving mission critical business objectives with state-of-the-art technologies and maximize their ability to deliver value to their customers, business value chain partners. As a Diversification Strategy, Kalven diversified its Business Units by including Supply chain, Operations Management, Business process management in its product portfolio.<br/><br/>
Kalven's heritage of success can be attributed to the technical partnership we form with each client. Kalven strives to become client's active technology and business solutions agent to effectively contribute to the strategic business goals by establishing a win-win relationship.<br/><br/>
Kalven leverages state-of-the-art process and system development and supply chain and operations management methodologies (CMM, Catalysis, 4Front, RUP, TQM, Lean, Six Sigma, Probability Statistics, Mathematical Modeling) to provide our clients with flexible, extensible, and reusable component-based solutions maximizing their return on technology investment.</p>
<h2>AI and Machine Learning Strategy</h2>
<p>Artificial Intelligence is the next chapter of Kalven's commitment to Solve, Innovate and Invent. Our strategy is to apply AI where it creates measurable business value, building on decades of experience in technology, supply chain, operations and business process management.</p>
<ul>
<li><span class="k-bold">Data first:</span> we help clients organize, govern and secure their data so that Machine Learning models are accurate, explainable and trustworthy.</li>
<li><span class="k-bold">Business outcomes:</span> every AI initiative starts with a clear metric (cost, cycle time, quality or customer satisfaction), in the tradition of our Lean, Six Sigma and Metrics Management work.</li>
<li><span class="k-bold">Proof of concept to production:</span> rapid pilots validate value early, then MLOps practices take models into production with monitoring and continuous improvement.</li>
<li><span class="k-bold">Responsible AI:</span> privacy, security, fairness and human oversight are designed in from day one.</li>
</ul>
<h2>Agentic AI: Our Approach to Growth</h2>
<p>Kalven sees Agentic AI, where AI agents plan and carry out multi-step work across business systems, as a major driver of growth for our clients and for Kalven. Our approach:</p>
<ul>
<li><span class="k-bold">Automate workflows, not just tasks:</span> agents that handle complete processes such as receivables, expense management, order entry and supplier follow-up, with people approving the decisions that matter.</li>
<li><span class="k-bold">Human in the loop:</span> clear checkpoints, audit trails and easy hand-off to people keep control with the business.</li>
<li><span class="k-bold">Built on Talent, Teamwork and Technology (T3):</span> our consultants combine domain expertise with AI engineering, and we upskill client teams to work alongside AI agents.</li>
<li><span class="k-bold">Products and partnerships:</span> Kalven is building AI-powered products, such as ${APP_NAME} for automated expense and hours management, and partners with leading cloud and AI platforms to deliver at scale.</li>
</ul>
<p>Kalven is an equal opportunity employer.</p>`,
  },
  {
    path: '/company/management',
    legacy: 'comp-mgmt.html',
    title: `Management`,
    section: `Company`,
    banner: '/site/images/banner_management.jpg',
    html: `<ul>
<li>70 Yrs of combined management experience</li>
<li>A management team with a can-do-it attitude</li>
<li>Customer Satisfaction is a passion</li>
<li>Impeccable Problem Solving, Innovation and Invention approach</li>
<li>Keeps up with the Market Dynamics and addresses the threats of competition through pro active Barrier to Entry Strategies</li>
<li>Quality Deliverables on the agreed upon Time Lines.</li>
</ul>`,
  },
  {
    path: '/company/careers',
    legacy: 'comp-careers-join.html',
    title: `Join Our Team`,
    section: `Company`,
    banner: '/site/images/banner_join_our_team.jpg',
    html: `<p>Kalven Technologies is a people oriented company with a vision to share and care for employees. Kalven realizes that our employees are the assets of the company, and does provide the best of the industry resources in advancing the needs of our professionals.<br/><br/>
Please mail, fax or e-mail your resume to Kalven. <br/><br/>
<strong>Kalven Technologies, Inc</strong><br/>
1701 E. Woodfield Rd, Suite 300<br/>
Schaumburg, IL 60173<br/><br/>
<strong>Email:</strong> <a href="mailto:resume@kalventech.com">resume@kalventech.com</a></p>`,
  },
  {
    path: '/company/careers/benefits',
    legacy: 'comp-careers-benefits.html',
    title: `Benefits`,
    section: `Company`,
    banner: '/site/images/banner_benefits.jpg',
    html: `<p>Kalven is committed to sponsoring a comprehensive benefits program for all eligible employees. In addition to receiving an equitable salary and having an equal opportunity for professional development and advancement, employees enjoy other benefits which enhance job satisfaction. Therefore, our package offers a mix of long term and short term compensation that is directly linked to an individual's performance.<br/><br/>
Full-time employees at Kalven are eligible for a wide range of benefits, including:
</p>
<ul>
<li>A competitive base salary</li>
<li>Health/Medical, Dental Care Coverage</li>
<li>Prescription Drug Plan</li>
<li>Life Insurance</li>
<li>Paid Holidays</li>
<li>Paid Overtime</li>
<li>Personal Time Off</li>
<li>Employee Referral Program</li>
<li>Relocation Assistance</li>
<li>Educational Assistance and Book Purchase Reimbursement</li>
<li>Green Card Sponsorship</li>
</ul>`,
  },
  {
    path: '/company/careers/openings',
    legacy: 'comp-careers-co.html',
    title: `Current Openings`,
    section: `Company`,
    banner: '/site/images/banner_current_openings.jpg',
    html: `<div class="k-openings">
<p>Kalven Technologies, Inc. has openings for the following positions in Illinois and various unanticipated locations throughout the U.S.
</p>
<h3>Business Systems Analyst </h3>
<p class="k-job">
Business Systems Analyst with bachelor’s degree in Business Administration, Computer Science, Engineering any,
Technology or related and 2 yrs of exp to develop and maintain a deep understanding of customer workflows and business requirements
to provide effective support. Collaborate with the Technical team to design, develop, and implement new functionality. Coordinate with Development,
QA, and Production Support teams to ensure clear communication, accurate verification, and thorough testing of functionality enhancements.
Conduct quality assurance reviews of deliverables produced by the Business Analyst (BA) team. Facilitate Joint Application Development (JAD) sessions with
stakeholders to gather and document detailed business requirements. Evaluate the performance and efficiency of existing systems, processes, and
procedures, and formulate actionable strategies for improvement.
<br/>
Work location is Schaumburg, IL with required travel and work from various unanticipated client worksites throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
<h3>IT Programmer</h3>
<p class="k-job">
IT Programmer with Associates degree in Commerce, Business Administration or related
and 3 yrs of exp to assist full life cycle development including requirements analysis, design, prototyping,
coding, unit testing, integration and test. Design, development, implementation, maintenance software development work.
Works with the technical team and interfaces directly with vendors to define data requirements and resolve data integrity;
prepare project status reports and make formal presentations to management as necessary
<br/>
Work location is Schaumburg, IL with required travel and work from various unanticipated client worksites throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
<h3>Sr. Systems Architect</h3>
<p class="k-job">
Kalven Technologies Inc has openings for the position Sr. Systems Architect with bachelor’s degree in Computer Science, Engineering any, Technology or related and 5 yrs of exp to evaluate the technical hardware &amp;
software infrastructure of the environment
and design applications to work optimally
within that environment. Understand the
business needs as described in use cases,
user stories and functional descriptions
and be able to translate them into technical/system
specifications that fit within the target
technical architecture. Provide standard
solutions and capture system requirements.
Experience with agile and waterfall methodologies.
Experience in SQL databases , relational
databases and cloud-based architecture with
containerization, micro services, and API
integrations.
<br/>
Work location is Schaumburg,IL with required travel to client locations throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
<h3>Software Engineer</h3>
<p class="k-job">
Kalven Technologies Inc has openings for the position of Software Engineer with Master degree in Computer Science, Engineering any, Technology or related to design,
develop,
implement, maintain and test business functions and web applications using a variety of languages, tools, methodologies and technologies. <br/>
- Develop, create and modify general computer applications software or specialized utility programs. <br/>
- Analyze user needs and develop software solutions. <br/>
- Design software or customize software for client use with the aim of optimizing operational efficiency. <br/>
Work location is Schaumburg,IL with required travel to client locations throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
<h3>Software Engineer/DevOps</h3>
<p class="k-job">
Kalven Technologies Inc is currently seeking a Software Engineer/DevOps.
<br/>
Responsibilities:<br/>
- Work with the development team to deploy and manage tools that support SDLC automation, configuration management, and release management. <br/>
- Create state-of-the-art technical architectures with automation to support complex delivery across a wide range of digital and enterprise applications.<br/>
- Strive for continuous improvement and build continuous integration, continuous development, and constant deployment pipeline (CI/CD Pipeline).<br/>
- Ability to communicate well with end users and the business users. <br/>
Degree Requirement: Bachelor’s degree in computer science, computer information systems, information technology, or a combination of education and
experience equating to the U.S. equivalent of a bachelor’s degree in one of the aforementioned subjects.
<br/>
Work location is Schaumburg,IL with required travel to client locations throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
<h3>Software Engineer</h3>
<p class="k-job">
Kalven Technologies Inc has openings for the position “Software Engineer” with Master’s degree in Computer/Data Science,
engineering any, Technology, Business Analytics or related to design, develop, implement, maintain and test business functions
and web applications using a variety of languages, tools, methodologies and technologies. Develop, create and modify general computer
applications software or specialized utility programs. Analyze user needs and develop software solutions.
Design software or customize software for client use with the aim of optimizing operational efficiency.
<br/>
Work location is Schaumburg,IL with required travel to client locations throughout the USA. <br/>
Please mail resumes to 1701 E.Woodfield Rd, Suite 300, Schaumburg, IL 60173 (or) e-mail : resume@kalventech.com
</p>
</div>`,
  },
  {
    path: '/company/certification',
    legacy: 'comp-certification.html',
    title: `Certifications`,
    section: `Company`,
    banner: '/site/images/banner_certifications.jpg',
    html: `<ul>
<li>Pega Systems Certification for Business Process Management</li>
<li>Sun Java Certification for Java Development</li>
<li>Operations Management Certification</li>
<li>Supply Chain Management Certification</li>
<li>Logistics Management Certification</li>
<li>Leadership Management Certification</li>
</ul>`,
  },
  {
    path: '/company/community',
    legacy: 'comp-comm.html',
    title: `Community`,
    section: `Company`,
    banner: '/site/images/banner_community.jpg',
    html: `<div class="k-logo-grid">
<div class="k-logo-card">
<a href="http://rmhc.org/" rel="noopener noreferrer" target="_blank"><img alt="Ronald McDonald House Charities" loading="lazy" src="/site/images/ronald.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://www.cunninghamhome.org/" rel="noopener noreferrer" target="_blank"><img alt="Cunningham" loading="lazy" src="/site/images/cunninggham.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://www.msillinois.org" rel="noopener noreferrer" target="_blank"><img alt="National Multiple Sclerosis" loading="lazy" src="/site/images/ms.jpg"/></a>
</div>
</div>`,
  },
  {
    path: '/company/membership',
    legacy: 'comp-membership.html',
    title: `Membership`,
    section: `Company`,
    banner: '/site/images/banner_membership.jpg',
    html: `<h2>Professional Memberships</h2>
<div class="k-logo-grid">
<div class="k-logo-card">
<a href="http://www.agilealliance.org/" rel="noopener noreferrer" target="_blank"><img alt="Agile Alliance" loading="lazy" src="/site/images/agile-alliance.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://agile2009.agilealliance.org/" rel="noopener noreferrer" target="_blank"><img alt="Agile2009" loading="lazy" src="/site/images/agile_2009.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://www.asq.org/" rel="noopener noreferrer" target="_blank"><img alt="ASQ" loading="lazy" src="/site/images/asq.jpg"/></a>
</div>
</div>
<h2>BioAPI™ Consortium</h2>
<div class="k-logo-grid">
<div class="k-logo-card">
<a href="http://www.bioapi.org/" rel="noopener noreferrer" target="_blank"><img alt="BioAPI" loading="lazy" src="/site/images/key.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://www.c-spin.net" rel="noopener noreferrer" target="_blank"><img alt="Spin" loading="lazy" src="/site/images/spin.jpg"/></a>
</div>
<div class="k-logo-card">
<a href="http://www.greaterohare.com/" rel="noopener noreferrer" target="_blank"><img alt="Greater O Hare Association" loading="lazy" src="/site/images/association.jpg"/></a>
</div>
</div>
<div class="k-logo-grid">
<div class="k-logo-card">
<a href="http://www.ieee.org/" rel="noopener noreferrer" target="_blank"><img alt="IEEE" loading="lazy" src="/site/images/ieee.jpg"/></a>
</div>
</div>`,
  },
  {
    path: '/contact',
    legacy: 'contactus.html',
    title: `Contact Us`,
    section: ``,
    banner: '/site/images/banner_contact_us.jpg',
    html: ``,
  },
  {
    path: '/resources',
    legacy: 'knowledge.html',
    title: `Knowledge Center`,
    section: ``,
    banner: '/site/images/banner_knowledge_center.jpg',
    html: `<div class="k-doc-list">
<ul>
<li><a href="/research">Research</a></li>
<li><a href="/case-studies">Case Studies</a></li>
<li><a href="/white-papers">White Papers</a></li>
</ul>
</div>`,
  },
  {
    path: '/free-business-assessment',
    legacy: 'business-assessment.html',
    title: `Free Business Assessment`,
    section: ``,
    banner: '/site/images/banner_free_business_assessment.jpg',
    html: ``,
  },
  {
    path: '/research',
    legacy: 'research.html',
    title: `Research`,
    section: ``,
    banner: '/site/images/banner_research.jpg',
    html: `<ul>
<li>We are a Invention, Innovation, Improvement driven organization.</li>
<li>We have formed a Research Center dedicated for Metrics Management called Advanced Metrics Management Research Institute(AMMRI)</li>
<li>AMMRI specializes in building Mathematical Models to represent the Businesses in different Vertical Markets and studying the impact of a sound metrics formulation to a Business scenario. Also, AMMRI incorporates the state of art Modeling Techniques, Probability &amp; Statistics and Economic Models to represent the Business Scenarios in the industry.</li>
<li>The outcome of this research is published on reputed Business Journals and Conferences.</li>
<li>AMMRI is proud to announce an invention of a Quality Concept. The invented concept is now tested against the various vertical markets to check for its validity. Once it is tested on the industry, AMMRI will patent its Quality Concept.</li>
<li>Apart from research, AMMRI also provides Education to our employees on the following tools and techniques</li>
<li>Metrics Management</li>
<li>Lean and Six Sigma</li>
<li>Operations Management</li>
<li>Operations Research</li>
<li>Supply Chain Management</li>
<li>Leadership</li>
</ul>`,
  },
  {
    path: '/case-studies',
    legacy: 'casestudies.html',
    title: `Case Studies`,
    section: ``,
    banner: '/site/images/banner_case_studies.jpg',
    html: `<div class="k-doc-list">
<ul>
<li><a href="/case-studies/poisson-distribution">A Probability design to manage resources</a></li>
<li><a href="/case-studies/automobile">Rapid Lean Six Sigma</a></li>
<li><a href="/case-studies/supply-chain-erp">A highly integrated Supply Chain Planning using SAP APO</a></li>
</ul>
</div>`,
  },
  {
    path: '/case-studies/supply-chain-erp',
    legacy: 'casestudy-scm.html',
    title: `SCM`,
    section: `Case Studies`,
    banner: '/site/images/banner_case_studies.jpg',
    html: `<div class="k-doc-list">
<h1>A highly integrated Supply Chain Planning using SAP APO</h1>
<h2><strong>Deliver visibility, integration and issue resolution</strong></h2>
<p>A Metal Manufacturing company designs its supply chain planning using Enterprise Resource Planning System-SAP Advanced Planning and Optimizer. The Planning System provided more supply chain visibility, issue resolution and simulation capabilities, reduced order-to-cash life cycle and inventory levels and brought about a proactive demand management framework for
different supply chain scenarios and frameworks.</p>
<p class="k-download"><a href="/site/casestudies/kalven-casestudy-scm-erp.pdf" rel="noopener" target="_blank">Download</a></p>
<p class="k-back"><a href="/case-studies">Back</a></p>
</div>`,
  },
  {
    path: '/case-studies/poisson-distribution',
    legacy: 'casestudy-poission.html',
    title: `Poission Distribution`,
    section: `Case Studies`,
    banner: '/site/images/banner_case_studies.jpg',
    html: `<div class="k-doc-list">
<h1>A Probability design to manage resources</h1>
<h2><strong>Drive efficiencies at optimized resources</strong></h2>
<p>One of the top 10 Logistics Companies in the world manages its Export Operations through
Probability Distribution Models. The models helped the operation manager to maximize the use of labor and its related resources and minimize the costs of labor and its corresponding resources. Inefficiencies in work load and time management were eliminated. The Probability Distribution Study suggested a uniform spread of labor resources based on the activities in the warehouse. In addition, the study also explained the labor and shipment activity patterns for better decision making of its operations and its resources.</p>
<p class="k-download"><a href="/site/casestudies/kalven-casestudy-operations-poissiondistribution.pdf" rel="noopener" target="_blank">Download</a></p>
<p class="k-back"><a href="/case-studies">Back</a></p>
</div>`,
  },
  {
    path: '/case-studies/automobile',
    legacy: 'automobile.html',
    title: `Automobile`,
    section: `Case Studies`,
    banner: '/site/images/banner_case_studies.jpg',
    html: `<div class="k-doc-list">
<h1>Rapid Lean Six Sigma</h1>
<h2><strong>Waste Reduction and a Strategic Six Sigma Approach</strong></h2>
<p>An Automaker’s Logistics Operations get designed on a Lean Six Sigma Methodology, a proven process improvement and statistical quality tool to eliminate waste and issues in Business Operations. A strong focus was given to the alignment of the Six Sigma Initiatives and the Strategic Goals of the Organization.</p>
<p class="k-download"><a href="/site/casestudies/kalven-automobile-casestudy1.pdf" rel="noopener" target="_blank">Download</a></p>
<p class="k-back"><a href="/case-studies">Back</a></p>
</div>`,
  },
  {
    path: '/white-papers',
    legacy: 'whitepapers.html',
    title: `White Papers`,
    section: ``,
    banner: '/site/images/banner_white_papers.jpg',
    html: `<div class="k-doc-list">
<ul>
<li><a href="/white-papers/supplier-carrier-management">A Modern outlook on Supplier and Carrier Selection</a></li>
</ul>
</div>`,
  },
  {
    path: '/white-papers/supplier-carrier-management',
    legacy: 'whitepaper-supplier-carrier.html',
    title: `SCM`,
    section: `White Papers`,
    banner: '/site/images/banner_white_papers.jpg',
    html: `<div class="k-doc-list">
<h1>A Modern outlook on Supplier and Carrier Selection</h1>
<h2><strong>Vendors are not just facilitators they are an integrated part of supply chain</strong></h2>
<p>Moving away from a traditional view of viewing a supplier or a carrier by just assessing them on the business values such as honesty, fairness, promises and quality, the Manufacturers or the Product owners have started to form long standing strategic relationships with the suppliers and carriers. As Strategic Partners, suppliers and carriers have to collaborate on processes
involving quality, productivity, flexibility, costs and logistics.</p>
<p class="k-download"><a href="/site/whitepapers/kalven-whitepapers-supplierandcarriermanagement.pdf" rel="noopener" target="_blank">Download</a></p>
<p class="k-back"><a href="/white-papers">Back</a></p>
</div>`,
  },
  {
    path: '/news-events',
    legacy: 'news-events.html',
    title: `News & Events`,
    section: ``,
    banner: '/site/images/banner_news_events.jpg',
    html: `<ul>
<li>2020 - Kalven's offshore Center of Excellence extends into Mobile application development and delivery.</li>
<li>2019 - Kalven wins the confidence of SMEs and Fortune 1000 companies in extending engineering and supply chain services onshore and offshore </li>
<li>2018 - Success continues with Rackspace, AWS, and other cloud engineering projects for customers and partners.</li>
<li>2017 - Kalven continues to grow in stregnth as a reliable partner in PEGA and Cloud Engineering projects</li>
<li>2016 - Kalven's certified PEGA Systems Architects were recognized by Major Health Insurance companies across the USA.</li>
<li>2016 - Kalven excels in project execution at various State Government Agencies, Banking and Healthcare/Insurance industry with project exectution partnerships</li>
<li>2015 - Kalven continues to extend IT services to EIConnect, Inc, Bectran, Inc. and other customers</li>
<li>2014 - Kalven successfully migrates JSP/Struts based application portal to Primefaces UI </li>
<li>2011 - Kalven attains Oracle Gold Partner status</li>
<li>2011 - Kalven signs strategic Software Development Partnership with Bectran, Inc - Providing Technology and Strategic Cloud based computing solutions </li>
<li>2010 - Kalven upgrades to Karat level at Greater O'Hare Association </li>
<li>2010 - Kalven demonstrates its new line of products and services at 2010 Greater O'Hare Association Business Expo</li>
<div class="k-gallery">
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-1_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-1.jpg"/></a></p>
</div>
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-2_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-2.jpg"/></a></p>
</div>
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-3_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-3.jpg"/></a></p>
</div>
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-4_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-4.jpg"/></a></p>
</div>
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-5_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-5.jpg"/></a></p>
</div>
<div class="k-gallery-item">
<p><a href="/site/images/newsimages/Prem_Pix-6_big.jpg" rel="noopener" target="_blank"><img alt="" loading="lazy" src="/site/images/newsimages/Prem_Pix-6.jpg"/></a></p>
</div>
</div>
<li>2010 - Kalven conducts a Supply Chain and Operations Management Open House in Elk Grove Village</li>
<li>2010 - Kalven launches Metrics Management Lab-AMMRI was designed to study the influence of Metrics on various vertical markets and publish research publications and patents.</li>
</ul>`,
  },
  {
    path: '/privacy',
    legacy: 'privacy.html',
    title: `Privacy`,
    section: ``,
    banner: '/site/images/banner_privacy_policy.jpg',
    html: `<p>
The information volunteered by you, the visitor will be dealt with utmost confidentiality.
It will be used for the specific purpose it is provided for. The information and the contact details provided would not be shared,
rented or sold to any third party. However, Kalven Tech retains the right to contact the person who has submitted the information at any
time unless otherwise specified. We may send emails to you at the email id given by you. We respect your privacy and in the event that you
choose to not receive such emails, we will take all steps to remove you from our list. We will make all efforts to respond to you in a timely
manner to fulfill your requests.
</p>
<br/>
<p>
Kalven Technologies Inc does not share personal data (specifically phone numbers/mobile information) without written consent with third parties / affiliates or partners..
</p>
<br/>
<p>
<p><span class="k-bold">USE OF PHONE NUMBERS FOR SMS</span></p>
Your phone numbers are primarily used to provide you with personalized services, updates, and job opportunties.
These text messages may relate to our products, services, or any updates that we think may interest you.
SMS messaging charges may be applied by your carrier.
</p>`,
  },
]

export const pageFor = (path: string): SitePageContent | undefined =>
  SITE_PAGES.find((p) => p.path === path.replace(/\/+$/, ''))
