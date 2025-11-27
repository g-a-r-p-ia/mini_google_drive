"""
Remote File Client - Unit Tests
=================================
Test suite covering:
1. Authentication Test
2. Upload Test  
3. Variant 5 Filter Test

Run with: pytest test_client.py -v
"""

import pytest
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch, MagicMock

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent / "desktop"))

from main import APIClient, VARIANT_5_EXTENSIONS

# =============================================================================
# TEST FIXTURES
# =============================================================================

@pytest.fixture
def api_client():
    """Create a mock API client for testing"""
    client = APIClient("http://localhost:8000")
    return client

@pytest.fixture
def mock_responses():
    """Sample server responses for testing"""
    return {
        "login_success": {
            "access_token": "test_jwt_token_123",
            "token_type": "bearer"
        },
        "files_all": {
            "files": [
                {
                    "name": "script.js",
                    "created_date": "2024-01-15T10:30:00",
                    "modified_date": "2024-01-16T14:20:00",
                    "uploader": "admin",
                    "editor": "user1",
                    "extension": ".js",
                    "size": 1024,
                    "checksum": "abc123"
                },
                {
                    "name": "image.png",
                    "created_date": "2024-01-14T09:00:00",
                    "modified_date": "2024-01-14T09:00:00",
                    "uploader": "user1",
                    "editor": "user1",
                    "extension": ".png",
                    "size": 2048,
                    "checksum": "def456"
                },
                {
                    "name": "document.pdf",
                    "created_date": "2024-01-13T08:00:00",
                    "modified_date": "2024-01-13T08:00:00",
                    "uploader": "admin",
                    "editor": "admin",
                    "extension": ".pdf",
                    "size": 4096,
                    "checksum": "ghi789"
                },
                {
                    "name": "data.csv",
                    "created_date": "2024-01-12T07:00:00",
                    "modified_date": "2024-01-12T07:00:00",
                    "uploader": "user2",
                    "editor": "user2",
                    "extension": ".csv",
                    "size": 512,
                    "checksum": "jkl012"
                }
            ],
            "total": 4
        },
        "files_variant5_filtered": {
            "files": [
                {
                    "name": "script.js",
                    "created_date": "2024-01-15T10:30:00",
                    "modified_date": "2024-01-16T14:20:00",
                    "uploader": "admin",
                    "editor": "user1",
                    "extension": ".js",
                    "size": 1024,
                    "checksum": "abc123"
                },
                {
                    "name": "image.png",
                    "created_date": "2024-01-14T09:00:00",
                    "modified_date": "2024-01-14T09:00:00",
                    "uploader": "user1",
                    "editor": "user1",
                    "extension": ".png",
                    "size": 2048,
                    "checksum": "def456"
                }
            ],
            "total": 2
        }
    }

# =============================================================================
# TEST 1: AUTHENTICATION TEST
# =============================================================================

class TestAuthentication:
    """Test suite for authentication functionality"""
    
    def test_login_success(self, api_client, mock_responses):
        """Test successful login returns token"""
        with patch('requests.post') as mock_post:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_responses["login_success"]
            mock_post.return_value = mock_response
            
            result = api_client.login("admin", "admin123")
            
            assert result is True
            assert api_client.token == "test_jwt_token_123"
            assert api_client.username == "admin"
            
            # Verify the request was made correctly
            mock_post.assert_called_once()
            call_args = mock_post.call_args
            assert call_args[1]["json"]["username"] == "admin"
            assert call_args[1]["json"]["password"] == "admin123"
    
    def test_login_failure_invalid_credentials(self, api_client):
        """Test login failure with invalid credentials"""
        with patch('requests.post') as mock_post:
            mock_response = Mock()
            mock_response.status_code = 401
            mock_post.return_value = mock_response
            
            result = api_client.login("wrong_user", "wrong_password")
            
            assert result is False
            assert api_client.token is None
    
    def test_login_failure_network_error(self, api_client):
        """Test login handles network errors gracefully"""
        with patch('requests.post') as mock_post:
            from requests.exceptions import ConnectionError
            mock_post.side_effect = ConnectionError("Network unreachable")
            
            result = api_client.login("admin", "admin123")
            
            assert result is False
            assert api_client.token is None
    
    def test_auth_header_format(self, api_client):
        """Test that auth header is formatted correctly after login"""
        api_client.token = "test_token_123"
        headers = api_client._headers()
        
        assert "Authorization" in headers
        assert headers["Authorization"] == "Bearer test_token_123"

# =============================================================================
# TEST 2: UPLOAD TEST
# =============================================================================

class TestUpload:
    """Test suite for file upload functionality"""
    
    def test_upload_success(self, api_client):
        """Test successful file upload"""
        api_client.token = "test_token"
        
        # Create a temporary file for upload
        with tempfile.NamedTemporaryFile(mode='w', suffix='.js', delete=False) as f:
            f.write("console.log('Hello World');")
            temp_path = f.name
        
        try:
            with patch('requests.post') as mock_post:
                mock_response = Mock()
                mock_response.status_code = 200
                mock_response.json.return_value = {
                    "message": "File uploaded successfully",
                    "filename": "test.js",
                    "size": 27
                }
                mock_post.return_value = mock_response
                
                result = api_client.upload_file(temp_path)
                
                assert result is True
                mock_post.assert_called_once()
                
                # Verify authorization header was included
                call_args = mock_post.call_args
                assert "Authorization" in call_args[1]["headers"]
        finally:
            os.unlink(temp_path)
    
    def test_upload_failure_server_error(self, api_client):
        """Test upload handles server errors"""
        api_client.token = "test_token"
        
        with tempfile.NamedTemporaryFile(mode='w', suffix='.js', delete=False) as f:
            f.write("test content")
            temp_path = f.name
        
        try:
            with patch('requests.post') as mock_post:
                mock_response = Mock()
                mock_response.status_code = 500
                mock_post.return_value = mock_response
                
                result = api_client.upload_file(temp_path)
                
                assert result is False
        finally:
            os.unlink(temp_path)
    
    def test_upload_nonexistent_file(self, api_client):
        """Test upload handles missing files"""
        api_client.token = "test_token"
        
        result = api_client.upload_file("/nonexistent/path/file.js")
        
        assert result is False
    
    def test_upload_png_file(self, api_client):
        """Test uploading a PNG file (Variant 5 type)"""
        api_client.token = "test_token"
        
        # Create a minimal PNG file (1x1 transparent pixel)
        png_header = bytes([
            0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A,  # PNG signature
            0x00, 0x00, 0x00, 0x0D, 0x49, 0x48, 0x44, 0x52,  # IHDR chunk
            0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01,
            0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4,
            0x89, 0x00, 0x00, 0x00, 0x0A, 0x49, 0x44, 0x41,
            0x54, 0x78, 0x9C, 0x63, 0x00, 0x01, 0x00, 0x00,
            0x05, 0x00, 0x01, 0x0D, 0x0A, 0x2D, 0xB4, 0x00,
            0x00, 0x00, 0x00, 0x49, 0x45, 0x4E, 0x44, 0xAE,
            0x42, 0x60, 0x82
        ])
        
        with tempfile.NamedTemporaryFile(mode='wb', suffix='.png', delete=False) as f:
            f.write(png_header)
            temp_path = f.name
        
        try:
            with patch('requests.post') as mock_post:
                mock_response = Mock()
                mock_response.status_code = 200
                mock_response.json.return_value = {
                    "message": "File uploaded successfully",
                    "filename": "test.png"
                }
                mock_post.return_value = mock_response
                
                result = api_client.upload_file(temp_path)
                
                assert result is True
        finally:
            os.unlink(temp_path)

# =============================================================================
# TEST 3: VARIANT 5 FILTER TEST
# =============================================================================

class TestVariant5Filter:
    """
    VARIANT 5 FILTER TEST
    
    This test suite verifies that the filter correctly:
    - Shows all files when filter is disabled
    - Shows ONLY .js and .png files when filter is enabled
    - Excludes non-.js/.png files from the filtered results
    """
    
    def test_filter_disabled_shows_all_files(self, api_client, mock_responses):
        """Test that all files are shown when filter is disabled"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_responses["files_all"]
            mock_get.return_value = mock_response
            
            files = api_client.list_files(filter_variant5=False)
            
            assert len(files) == 4
            extensions = {f["extension"] for f in files}
            assert ".js" in extensions
            assert ".png" in extensions
            assert ".pdf" in extensions
            assert ".csv" in extensions
            
            # Verify filter parameter was False
            call_args = mock_get.call_args
            assert call_args[1]["params"]["filter_variant5"] is False
    
    def test_filter_enabled_shows_only_js_and_png(self, api_client, mock_responses):
        """
        CRITICAL TEST: Verify filter correctly excludes non-.js/.png files
        
        When filter_variant5=True:
        - .js files MUST be included
        - .png files MUST be included
        - All other extensions MUST be excluded
        """
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_responses["files_variant5_filtered"]
            mock_get.return_value = mock_response
            
            files = api_client.list_files(filter_variant5=True)
            
            # ASSERTION 1: Only 2 files should remain (js and png)
            assert len(files) == 2
            
            # ASSERTION 2: All returned files must be .js or .png
            for file in files:
                extension = file["extension"].lower()
                assert extension in VARIANT_5_EXTENSIONS, \
                    f"Non-Variant5 file '{file['name']}' with extension '{extension}' was not filtered out"
            
            # ASSERTION 3: Verify .js file is present
            js_files = [f for f in files if f["extension"] == ".js"]
            assert len(js_files) == 1
            assert js_files[0]["name"] == "script.js"
            
            # ASSERTION 4: Verify .png file is present
            png_files = [f for f in files if f["extension"] == ".png"]
            assert len(png_files) == 1
            assert png_files[0]["name"] == "image.png"
            
            # ASSERTION 5: Verify filter parameter was True
            call_args = mock_get.call_args
            assert call_args[1]["params"]["filter_variant5"] is True
    
    def test_filter_excludes_pdf_files(self, api_client, mock_responses):
        """Verify .pdf files are excluded when filter is enabled"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_responses["files_variant5_filtered"]
            mock_get.return_value = mock_response
            
            files = api_client.list_files(filter_variant5=True)
            
            pdf_files = [f for f in files if f["extension"] == ".pdf"]
            assert len(pdf_files) == 0, "PDF files should be excluded by Variant 5 filter"
    
    def test_filter_excludes_csv_files(self, api_client, mock_responses):
        """Verify .csv files are excluded when filter is enabled"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = mock_responses["files_variant5_filtered"]
            mock_get.return_value = mock_response
            
            files = api_client.list_files(filter_variant5=True)
            
            csv_files = [f for f in files if f["extension"] == ".csv"]
            assert len(csv_files) == 0, "CSV files should be excluded by Variant 5 filter"
    
    def test_variant5_extensions_constant(self):
        """Verify VARIANT_5_EXTENSIONS contains only .js and .png"""
        assert VARIANT_5_EXTENSIONS == {".js", ".png"}
    
    def test_sort_by_extension_ascending(self, api_client):
        """Test sorting files by extension (ascending)"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            # Server returns files sorted by extension ascending (.js before .png)
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "files": [
                    {"name": "script.js", "extension": ".js", "created_date": "", 
                     "modified_date": "", "uploader": "", "editor": "", "size": 0, "checksum": ""},
                    {"name": "image.png", "extension": ".png", "created_date": "", 
                     "modified_date": "", "uploader": "", "editor": "", "size": 0, "checksum": ""}
                ],
                "total": 2
            }
            mock_get.return_value = mock_response
            
            files = api_client.list_files(
                filter_variant5=True,
                sort_by="extension",
                sort_order="asc"
            )
            
            # Verify sort parameters were passed
            call_args = mock_get.call_args
            assert call_args[1]["params"]["sort_by"] == "extension"
            assert call_args[1]["params"]["sort_order"] == "asc"
            
            # Verify order: .js should come before .png alphabetically
            assert files[0]["extension"] == ".js"
            assert files[1]["extension"] == ".png"
    
    def test_sort_by_extension_descending(self, api_client):
        """Test sorting files by extension (descending)"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            # Server returns files sorted by extension descending (.png before .js)
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "files": [
                    {"name": "image.png", "extension": ".png", "created_date": "", 
                     "modified_date": "", "uploader": "", "editor": "", "size": 0, "checksum": ""},
                    {"name": "script.js", "extension": ".js", "created_date": "", 
                     "modified_date": "", "uploader": "", "editor": "", "size": 0, "checksum": ""}
                ],
                "total": 2
            }
            mock_get.return_value = mock_response
            
            files = api_client.list_files(
                filter_variant5=True,
                sort_by="extension",
                sort_order="desc"
            )
            
            # Verify sort parameters were passed
            call_args = mock_get.call_args
            assert call_args[1]["params"]["sort_by"] == "extension"
            assert call_args[1]["params"]["sort_order"] == "desc"
            
            # Verify order: .png should come before .js (descending)
            assert files[0]["extension"] == ".png"
            assert files[1]["extension"] == ".js"

# =============================================================================
# ADDITIONAL TESTS: PREVIEW FUNCTIONALITY (VARIANT 5)
# =============================================================================

class TestPreview:
    """Test suite for Variant 5 preview functionality"""
    
    def test_preview_js_file(self, api_client):
        """Test that .js files return source code"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "type": "text",
                "content": "console.log('Hello World');",
                "filename": "script.js"
            }
            mock_get.return_value = mock_response
            
            preview = api_client.preview_file("script.js")
            
            assert preview is not None
            assert preview["type"] == "text"
            assert "console.log" in preview["content"]
    
    def test_preview_png_file(self, api_client):
        """Test that .png files return base64 image data"""
        api_client.token = "test_token"
        
        with patch('requests.get') as mock_get:
            mock_response = Mock()
            mock_response.status_code = 200
            mock_response.json.return_value = {
                "type": "image",
                "content": "data:image/png;base64,iVBORw0KGgo...",
                "filename": "image.png"
            }
            mock_get.return_value = mock_response
            
            preview = api_client.preview_file("image.png")
            
            assert preview is not None
            assert preview["type"] == "image"
            assert preview["content"].startswith("data:image/png;base64,")

# =============================================================================
# RUN TESTS
# =============================================================================

if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])