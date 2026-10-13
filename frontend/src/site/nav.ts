// Kalven Technologies public site: brand colours and the navigation (same menus as the original
// kalventech.com). Every link points at a page inside this app.

// Taken from the original site's stylesheet and logo.
export const NAVY = '#183376'
export const BLUE = '#295a8e'
export const SKY = '#0072bc'

export interface NavLink { label: string; to: string }
/** A heading inside a menu, with its own links (e.g. Services > Industry Solutions). */
export interface NavGroup { label: string; links: NavLink[] }
export interface NavMenu { label: string; to?: string; items?: (NavLink | NavGroup)[] }

export const isGroup = (item: NavLink | NavGroup): item is NavGroup => 'links' in item

export const NAV: NavMenu[] = [
  {
    label: 'Our Customers',
    items: [
      { label: 'Customer Roster', to: '/customers' },
      { label: 'Testimonials', to: '/customers/testimonials' },
    ],
  },
  { label: 'Partners', to: '/partners' },
  {
    label: 'Products',
    items: [
      { label: 'Technology', to: '/products/technology' },
      { label: 'Supply Chain', to: '/products/supply-chain' },
      { label: 'Operations', to: '/products/operations' },
    ],
  },
  {
    label: 'Services',
    items: [
      {
        label: 'Industry Solutions',
        links: [
          { label: 'Technology', to: '/services/technology' },
          { label: 'Supply Chain', to: '/services/supply-chain' },
          { label: 'BPM', to: '/services/bpm' },
          { label: 'Operations: Business', to: '/services/operations/business' },
          { label: 'Operations: Industrial', to: '/services/operations/industrial' },
          { label: 'Operations: Quality', to: '/services/operations/quality' },
        ],
      },
      { label: 'Software Development', to: '/services/software-development' },
      { label: 'Resource Augmentation', to: '/services/resource-augmentation' },
    ],
  },
  {
    label: 'Company',
    items: [
      { label: 'Profile', to: '/company/profile' },
      { label: 'Management', to: '/company/management' },
      {
        label: 'Career',
        links: [
          { label: 'Join Our Team', to: '/company/careers' },
          { label: 'Benefits', to: '/company/careers/benefits' },
          { label: 'Current Openings', to: '/company/careers/openings' },
        ],
      },
      { label: 'Certification', to: '/company/certification' },
      { label: 'Community', to: '/company/community' },
      { label: 'Membership', to: '/company/membership' },
      { label: 'Contact Us', to: '/contact' },
    ],
  },
  { label: 'Resources', to: '/resources' },
]

export const EXPLORE: NavLink[] = [
  { label: 'Free Business Assessment', to: '/free-business-assessment' },
  { label: 'Research', to: '/research' },
  { label: 'Case Studies', to: '/case-studies' },
  { label: 'White Papers', to: '/white-papers' },
  { label: 'News & Events', to: '/news-events' },
]

export const FOOTER_LINKS: NavLink[] = [
  { label: 'About', to: '/company/profile' },
  { label: 'Privacy Policy', to: '/privacy' },
  { label: 'Contact Us', to: '/contact' },
]
