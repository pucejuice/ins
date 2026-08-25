# Templated Inspection App - URL Parameter Guide

## Overview
The templated inspection app now supports loading data via URL parameters, including project information and inspection questions.

---

## Project Data Parameters

### Supported Parameters

| Field | Full Name | Short Name | Format | Example |
|-------|-----------|------------|--------|---------|
| Project Number | `projectNumber` | `project` | Text | `234605` |
| Address | `projectAddress` | `address` | Text | `123 Main St` |
| Inspector | `inspectorName` | `inspector` | Text | `John Smith` |
| Purpose | `inspectionPurpose` | `purpose` | Text | `Frame Inspection` |
| Date | `inspectionDate` | `date` | YYYY-MM-DD | `2025-11-25` |

### Example URL (Project Data Only)
```
inspection.html?project=234605&address=42 Oak Street&inspector=John Smith&purpose=Slab Inspection&date=2025-11-25
```

---

## Question Template Parameters

You have **THREE options** for loading inspection questions:

### Option 1: Simple URL Format (Recommended for short lists)

**Best for:** 3-8 simple yes/no questions

**Parameter:** `questions` or `q`

**Format:** Separate questions with pipe `|` character

**Each question becomes:** Yes/No/N/A with photo required on "No"

**Example:**
```
inspection.html?q=Formwork level|Reo as per plans|Starter bars positioned|Vapour barrier installed
```

**Pros:**
- Quick and easy
- No external file needed
- Good for simple checklists

**Cons:**
- Limited to ~8 questions (URL length limits)
- All questions are Yes/No/N/A format
- No customization of photo requirements

**Maximum length:** ~2000 characters (browser dependent)

---

### Option 2: JSON URL (Recommended for complex templates)

**Best for:** Complex templates with many questions or mixed question types

**Parameter:** `templateUrl` or `template`

**Format:** URL pointing to a JSON file

**Example:**
```
inspection.html?template=https://yourserver.com/templates/slab-inspection.json
```

**JSON Format:**
```json
{
  "title": "Slab Inspection",
  "questions": [
    {
      "id": "q1",
      "text": "Formwork level and square",
      "type": "yes-no-na",
      "options": ["Yes", "No", "N/A"],
      "photoRequired": "conditional",
      "photoRequiredFor": ["No"]
    },
    {
      "id": "q2",
      "text": "Overall quality",
      "type": "multi-select",
      "options": [
        "Formwork secure",
        "No debris",
        "Ready for concrete"
      ],
      "photoRequired": "always",
      "photoRequiredFor": []
    }
  ]
}
```

**Pros:**
- Unlimited number of questions
- Full customization (multi-select, photo requirements, etc.)
- Reusable templates
- Easy to maintain centrally

**Cons:**
- Requires hosting the JSON file
- Needs CORS enabled on the server

---

### Option 3: Default Template (Built-in)

**Best for:** Standard frame inspections

Just use the app without parameters - loads the built-in frame inspection template.

---

## Complete Usage Examples

### Example 1: Simple Project with URL Questions
```
inspection.html?project=234605&address=15 Pine Ave&inspector=John&q=Slab level|Reo spacing|Mesh overlap|Edge forms
```

### Example 2: Project Data + JSON Template
```
inspection.html?project=234606&address=42 Oak St&inspector=Sarah&purpose=Slab Inspection&template=https://example.com/slab-template.json
```

### Example 3: Just Questions (uses default project fields)
```
inspection.html?q=Wall frames plumb|Noggins at 600|Bracing installed|Top plates level
```

### Example 4: Full Parameters
```
inspection.html?project=234607&address=28 Elm Street&inspector=Mike Jones&purpose=Pre-line Inspection&date=2025-11-28&template=https://example.com/preline-template.json
```

---

## URL Length Considerations

### Browser Limits:
- **Chrome/Edge:** ~32,000 characters
- **Firefox:** ~65,000 characters  
- **Safari:** ~80,000 characters
- **IE/Old browsers:** ~2,000 characters (avoid if possible)

### Recommendations:

**For 1-8 simple questions:**
- Use URL format (`?q=Question1|Question2|...`)
- Total URL should stay under 2000 characters for maximum compatibility

**For 8+ questions or complex templates:**
- Use JSON template URL (`?template=https://...`)
- No practical limit on template complexity

---

## Hosting JSON Templates

### Option 1: GitHub Pages (Free)
1. Create a repository
2. Add your JSON files to a folder (e.g., `/templates/`)
3. Enable GitHub Pages
4. Use URL: `https://username.github.io/repo/templates/slab.json`

### Option 2: Your own server
1. Host JSON files on your web server
2. Ensure CORS is enabled:
   ```
   Access-Control-Allow-Origin: *
   ```

### Option 3: Cloud Storage (AWS S3, Google Cloud Storage)
1. Upload JSON files
2. Make them publicly readable
3. Enable CORS on the bucket

---

## Question Types Supported

### 1. Yes/No/N/A
```json
{
  "id": "q1",
  "text": "Question text here",
  "type": "yes-no-na",
  "options": ["Yes", "No", "N/A"],
  "photoRequired": "conditional",
  "photoRequiredFor": ["No"]
}
```

### 2. Multi-select
```json
{
  "id": "q2",
  "text": "Check all that apply",
  "type": "multi-select",
  "options": [
    "Option 1",
    "Option 2",
    "Option 3"
  ],
  "photoRequired": "always",
  "photoRequiredFor": []
}
```

### Photo Requirements:
- `"always"` - Photo always required
- `"conditional"` - Photo required based on `photoRequiredFor` array
- `"never"` - No photo required

---

## Tips & Best Practices

### URL Generation
Use JavaScript to build URLs programmatically:
```javascript
const baseUrl = 'inspection.html';
const params = new URLSearchParams({
  project: '234605',
  address: '42 Oak Street',
  inspector: 'John Smith',
  purpose: 'Frame Inspection',
  date: '2025-11-25'
});
const url = `${baseUrl}?${params.toString()}`;
```

### QR Code Generation
Generate QR codes with pre-filled data:
```
https://yoursite.com/inspection.html?project=234605&template=https://yoursite.com/frame.json
```

### From Spreadsheets
Create formulas to generate URLs:
```
="inspection.html?project="&A2&"&address="&B2&"&inspector="&C2
```

---

## Security Notes

1. **JSON Templates:** Anyone with the URL can access the template
2. **URL Parameters:** Visible in browser history
3. **No Sensitive Data:** Don't put passwords or sensitive info in URLs
4. **HTTPS:** Use HTTPS for template URLs when possible

---

## Troubleshooting

**Questions not loading?**
- Check browser console for errors
- Verify JSON file is accessible
- Ensure CORS is enabled on server

**URL too long?**
- Switch from `?q=...` format to JSON template
- Use shorter question text
- Host template externally

**Parameters not applying?**
- Check URL encoding (spaces should be `%20` or `+`)
- Verify parameter names are correct
- Check browser console for errors
